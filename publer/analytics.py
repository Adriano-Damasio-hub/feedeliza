from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
import html
import re
from typing import Iterable, Any

from django.db import transaction
from django.utils import timezone

from .models import (
    ClientePublerConfig,
    ClientePublerAccount,
    PublerAccount,
    PublerWorkspace,
    PublerAnalyticsChart,
    PublerChartSnapshot,
    PublerPostInsightsSnapshot,
    PublerHashtagInsightsSnapshot,
)
from .services import publer_request, PublerAPIError

CHARTS_TTL_HOURS = 24
SNAPSHOT_TTL_HOURS = 6
INSIGHTS_TTL_HOURS = 6
HASHTAG_TTL_HOURS = 12

CHART_TITLE_PT = {
    "followers": "Seguidores",
    "ages": "Demografia",
    "countries": "Principais países",
    "engagement_rate": "Taxa de engajamento",
    "post_engagement": "Engajamentos",
    "post_reach": "Alcance",
    "reach_rate": "Taxa de alcance",
    "video_views": "Visualizações de vídeo",
}

CHART_TOOLTIP_PT = {
    "followers": "Quantidade de seguidores acumulada desde o início da coleta de insights.",
    "ages": "Distribuição do público por faixa etária e gênero no período selecionado.",
    "countries": "Países onde a maior parte dos seguidores está localizada.",
    "engagement_rate": "Engajamentos divididos pelo alcance dos posts publicados no período selecionado.",
    "post_engagement": "Total de curtidas, comentários, compartilhamentos e salvamentos dos posts do período.",
    "post_reach": "Número de pessoas que visualizaram seus posts e anúncios no período selecionado, independente da data de publicação. Métrica estimada.",
    "reach_rate": "Alcance dividido pelo número de seguidores dos posts publicados no período selecionado.",
    "video_views": "Quantidade de visualizações dos vídeos publicados no período selecionado.",
}


def _now():
    return timezone.now()


def _as_date(value: Any) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
        except ValueError:
            return None
    return None


def _format_number(value: float | int | None, show_percentage: bool = False) -> str:
    if value is None:
        return "—"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "—"
    if show_percentage:
        return f"{num:.1f}%"
    if abs(num) >= 1000:
        return f"{num:,.0f}".replace(",", ".")
    if num.is_integer():
        return str(int(num))
    return f"{num:.2f}"


def _safe_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for key in ("text", "value", "label", "title"):
            inner = value.get(key)
            if isinstance(inner, str):
                return inner.strip()
    return ""


def _strip_html_text(value: Any) -> str:
    text = _safe_text(value)
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _localize_chart_texts(chart_id: str, title: str, tooltip: str) -> tuple[str, str]:
    cid = (chart_id or "").strip().lower()
    localized_title = CHART_TITLE_PT.get(cid) or _safe_text(title)
    localized_tooltip = CHART_TOOLTIP_PT.get(cid) or _strip_html_text(tooltip)
    if not localized_tooltip and localized_title:
        localized_tooltip = f"Métrica de {localized_title.lower()} no período selecionado."
    return localized_title, localized_tooltip


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str):
        return None

    raw = value.strip().replace("\xa0", "").replace("%", "")
    if not raw:
        return None

    if "," in raw and "." in raw:
        if raw.rfind(",") > raw.rfind("."):
            # Ex.: "1.234,56" -> "1234.56"
            raw = raw.replace(".", "").replace(",", ".")
        else:
            # Ex.: "1,234.56" -> "1234.56"
            raw = raw.replace(",", "")
    elif "," in raw:
        parts = raw.split(",")
        # Ex.: "12,5" (decimal) vs "1,234" (milhar)
        if len(parts) == 2 and len(parts[1]) <= 2:
            raw = ".".join(parts)
        else:
            raw = "".join(parts)

    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _trend(current: float | int | None, previous: float | int | None) -> dict:
    cur = float(current or 0)
    prev = float(previous or 0)
    delta = cur - prev
    if prev == 0:
        if cur == 0:
            pct = 0
            direction = "flat"
        else:
            pct = 100
            direction = "up"
    else:
        pct = int(round((delta / prev) * 100))
        direction = "up" if delta > 0 else "down" if delta < 0 else "flat"
    return {"delta": delta, "pct": pct, "dir": direction}


def _series_to_map(series: Iterable[dict]) -> dict[str, float]:
    data = defaultdict(float)
    for point in series or []:
        if not isinstance(point, dict):
            continue
        day = point.get("date") or point.get("day")
        if not day:
            continue
        value = point.get("value")
        if value is None:
            value = point.get("last_value")
        try:
            data[str(day)] += float(value or 0)
        except (TypeError, ValueError):
            continue
    return data


def _merge_series(series_list: Iterable[Iterable[dict]]) -> list[tuple[str, float]]:
    merged = defaultdict(float)
    for series in series_list:
        for day, value in _series_to_map(series).items():
            merged[day] += value
    return sorted(merged.items(), key=lambda x: x[0])


def list_workspace_charts(workspace: PublerWorkspace, *, force: bool = False) -> list[PublerAnalyticsChart]:
    if not workspace or not workspace.publer_id:
        return []

    cutoff = _now() - timedelta(hours=CHARTS_TTL_HOURS)
    cached = list(PublerAnalyticsChart.objects.filter(workspace=workspace))
    if cached and not force and any(c.synced_at and c.synced_at >= cutoff for c in cached):
        return cached

    payload = publer_request(
        method="GET",
        path="/analytics/charts",
        workspace_id=str(workspace.publer_id),
    )
    if not isinstance(payload, list):
        raise PublerAPIError("Formato inesperado ao listar charts de analytics.")

    now = _now()
    chart_ids: list[str] = []
    with transaction.atomic():
        for raw in payload:
            if not isinstance(raw, dict):
                continue
            chart_id = (raw.get("id") or "").strip()
            if not chart_id:
                continue
            chart_ids.append(chart_id)
            PublerAnalyticsChart.objects.update_or_create(
                workspace=workspace,
                chart_id=chart_id,
                defaults={
                    "title": _safe_text(raw.get("title")),
                    "group_id": _safe_text(raw.get("group_id")),
                    "tooltip": _safe_text(raw.get("tooltip")),
                    "chart_type": _safe_text(raw.get("type")),
                    "last_value": bool(raw.get("last_value")),
                    "show_percentage": bool(raw.get("show_percentage")),
                    "raw": raw,
                    "synced_at": now,
                },
            )
        if chart_ids:
            PublerAnalyticsChart.objects.filter(workspace=workspace).exclude(chart_id__in=chart_ids).delete()
    return list(PublerAnalyticsChart.objects.filter(workspace=workspace))


def _should_refresh(snapshot_time: datetime | None, ttl_hours: int) -> bool:
    if not snapshot_time:
        return True
    return snapshot_time < (_now() - timedelta(hours=ttl_hours))


def sync_chart_snapshots(
    account: PublerAccount,
    chart_ids: list[str],
    *,
    date_from: date,
    date_to: date,
    period_days: int,
    force: bool = False,
) -> None:
    if not account or not account.publer_id or not account.workspace_id or not chart_ids:
        return

    existing = {
        snap.chart_id: snap
        for snap in PublerChartSnapshot.objects.filter(
            account=account,
            period_days=period_days,
            date_from=date_from,
            date_to=date_to,
        )
    }

    to_fetch = [
        cid
        for cid in chart_ids
        if force or cid not in existing or _should_refresh(existing[cid].synced_at, SNAPSHOT_TTL_HOURS)
    ]
    if not to_fetch:
        return

    batch_size = 10
    now = _now()
    for idx in range(0, len(to_fetch), batch_size):
        batch = to_fetch[idx : idx + batch_size]
        params = [("chart_ids[]", cid) for cid in batch]
        params.append(("from", date_from.isoformat()))
        params.append(("to", date_to.isoformat()))

        payload = publer_request(
            method="GET",
            path=f"/analytics/{account.publer_id}/chart_data",
            params=params,
            workspace_id=str(account.workspace.publer_id),
        )
        current = payload.get("current") if isinstance(payload, dict) else {}
        previous = payload.get("previous") if isinstance(payload, dict) else {}

        for cid in batch:
            curr = current.get(cid) if isinstance(current, dict) else {}
            prev = previous.get(cid) if isinstance(previous, dict) else {}
            if isinstance(curr, list):
                curr = {"data": curr}
            if isinstance(prev, list):
                prev = {"data": prev}
            curr = curr if isinstance(curr, dict) else {}
            prev = prev if isinstance(prev, dict) else {}
            defaults = {
                "current": curr,
                "previous": prev,
                "total_current": curr.get("total"),
                "total_previous": prev.get("total"),
                "last_value_current": curr.get("last_value"),
                "last_value_previous": prev.get("last_value"),
                "synced_at": now,
            }
            PublerChartSnapshot.objects.update_or_create(
                account=account,
                chart_id=cid,
                period_days=period_days,
                date_from=date_from,
                date_to=date_to,
                defaults=defaults,
            )


def sync_post_insights(
    account: PublerAccount,
    *,
    date_from: date,
    date_to: date,
    period_days: int,
    sort_by: str = "engagement",
    sort_type: str = "DESC",
    force: bool = False,
) -> None:
    if not account or not account.publer_id or not account.workspace_id:
        return

    snap = PublerPostInsightsSnapshot.objects.filter(
        account=account,
        period_days=period_days,
        date_from=date_from,
        date_to=date_to,
        sort_by=sort_by,
        sort_type=sort_type,
    ).first()

    if not force and snap and not _should_refresh(snap.synced_at, INSIGHTS_TTL_HOURS):
        return

    params = {
        "from": date_from.isoformat(),
        "to": date_to.isoformat(),
        "sort_by": sort_by,
        "sort_type": sort_type,
        "page": 0,
    }
    payload = publer_request(
        method="GET",
        path=f"/analytics/{account.publer_id}/post_insights",
        params=params,
        workspace_id=str(account.workspace.publer_id),
    )
    PublerPostInsightsSnapshot.objects.update_or_create(
        account=account,
        period_days=period_days,
        date_from=date_from,
        date_to=date_to,
        sort_by=sort_by,
        sort_type=sort_type,
        defaults={"data": payload if isinstance(payload, dict) else {"raw": payload}, "synced_at": _now()},
    )


def sync_hashtag_insights(
    account: PublerAccount,
    *,
    date_from: date,
    date_to: date,
    period_days: int,
    sort_by: str = "posts",
    sort_type: str = "DESC",
    query: str = "",
    force: bool = False,
) -> None:
    if not account or not account.publer_id or not account.workspace_id:
        return

    snap = PublerHashtagInsightsSnapshot.objects.filter(
        account=account,
        period_days=period_days,
        date_from=date_from,
        date_to=date_to,
        sort_by=sort_by,
        sort_type=sort_type,
        query=query,
    ).first()

    if not force and snap and not _should_refresh(snap.synced_at, HASHTAG_TTL_HOURS):
        return

    params = {
        "from": date_from.isoformat(),
        "to": date_to.isoformat(),
        "sort_by": sort_by,
        "sort_type": sort_type,
        "page": 0,
    }
    if query:
        params["query"] = query

    payload = publer_request(
        method="GET",
        path=f"/analytics/{account.publer_id}/hashtag_insights",
        params=params,
        workspace_id=str(account.workspace.publer_id),
    )
    PublerHashtagInsightsSnapshot.objects.update_or_create(
        account=account,
        period_days=period_days,
        date_from=date_from,
        date_to=date_to,
        sort_by=sort_by,
        sort_type=sort_type,
        query=query,
        defaults={"data": payload if isinstance(payload, dict) else {"raw": payload}, "synced_at": _now()},
    )


def _sum_nested_values(payload: dict) -> float | None:
    data = payload.get("data")
    if not isinstance(data, list):
        return None
    total = 0.0
    found = False
    for item in data:
        if not isinstance(item, dict):
            continue
        if "value" in item or "last_value" in item:
            val = item.get("value", item.get("last_value"))
            try:
                total += float(val or 0)
                found = True
            except (TypeError, ValueError):
                continue
        values = item.get("values")
        if isinstance(values, list):
            for sub in values:
                if not isinstance(sub, dict):
                    continue
                val = sub.get("value", sub.get("count", sub.get("total")))
                try:
                    total += float(val or 0)
                    found = True
                except (TypeError, ValueError):
                    continue
    return total if found else None


def _aggregate_simple_label_breakdown(
    snapshots: Iterable[PublerChartSnapshot],
    *,
    source_field: str,
    limit: int = 8,
) -> tuple[list[dict], float | None]:
    totals: dict[str, float] = defaultdict(float)
    for snap in snapshots:
        payload = getattr(snap, source_field, None)
        if not isinstance(payload, dict):
            continue
        data = payload.get("data")
        if not isinstance(data, list):
            continue
        for row in data:
            if not isinstance(row, dict):
                continue
            label = _safe_text(row.get("label"))
            if not label:
                continue
            value = _to_float(row.get("value", row.get("last_value")))
            if value is None:
                continue
            totals[label] += value

    if not totals:
        return [], None

    grand_total = sum(totals.values())
    bars = []
    for label, value in sorted(totals.items(), key=lambda item: item[1], reverse=True)[:limit]:
        pct = ((value / grand_total) * 100) if grand_total > 0 else 0.0
        bars.append(
            {
                "label": label,
                "value": value,
                "display_value": _format_number(value),
                "pct": pct,
                "pct_css": f"{pct:.1f}",
                "details": f"{pct:.1f}%",
            }
        )
    return bars, grand_total


def _aggregate_demographics_breakdown(
    snapshots: Iterable[PublerChartSnapshot],
    *,
    source_field: str,
    limit: int = 8,
) -> tuple[list[dict], float | None]:
    by_range: dict[str, dict[str, float]] = {}
    order: list[str] = []

    for snap in snapshots:
        payload = getattr(snap, source_field, None)
        if not isinstance(payload, dict):
            continue
        data = payload.get("data")
        if not isinstance(data, list):
            continue
        for row in data:
            if not isinstance(row, dict):
                continue
            age_range = _safe_text(row.get("label"))
            if not age_range:
                continue
            bucket = by_range.setdefault(age_range, defaultdict(float))
            if age_range not in order:
                order.append(age_range)

            parts = row.get("values")
            if isinstance(parts, list) and parts:
                for part in parts:
                    if not isinstance(part, dict):
                        continue
                    label = _safe_text(part.get("label")).lower() or "outros"
                    value = _to_float(part.get("value", part.get("count", part.get("total"))))
                    if value is None:
                        continue
                    bucket[label] += value
                continue

            value = _to_float(row.get("value"))
            if value is not None:
                bucket["total"] += value

    bars = []
    for age_range in order[:limit]:
        bucket = by_range.get(age_range, {})
        women = float(bucket.get("women") or 0.0)
        men = float(bucket.get("men") or 0.0)
        unspecified = float(bucket.get("unspecified") or 0.0) + float(bucket.get("unknown") or 0.0)
        others = float(
            sum(
                value
                for key, value in bucket.items()
                if key not in {"women", "men", "unspecified", "unknown", "total"}
            )
        )
        total = women + men + unspecified + others
        if total <= 0:
            fallback_total = float(bucket.get("total") or 0.0)
            if fallback_total <= 0:
                continue
            total = fallback_total

        details = []
        segments = []
        if women > 0:
            segments.append(
                {
                    "key": "women",
                    "label": "F",
                    "value": women,
                    "display_value": _format_number(women),
                }
            )
        if men > 0:
            segments.append(
                {
                    "key": "men",
                    "label": "M",
                    "value": men,
                    "display_value": _format_number(men),
                }
            )
        if unspecified > 0:
            segments.append(
                {
                    "key": "unspecified",
                    "label": "N/I",
                    "value": unspecified,
                    "display_value": _format_number(unspecified),
                }
            )
        if others > 0:
            segments.append(
                {
                    "key": "others",
                    "label": "Outros",
                    "value": others,
                    "display_value": _format_number(others),
                }
            )

        if not segments:
            segments.append(
                {
                    "key": "others",
                    "label": "Total",
                    "value": total,
                    "display_value": _format_number(total),
                }
            )

        for segment in segments:
            segment["pct"] = (float(segment["value"]) / total) * 100 if total > 0 else 0.0
            segment["pct_css"] = f"{segment['pct']:.1f}"

        if women:
            details.append(f"F {_format_number(women)}")
        if men:
            details.append(f"M {_format_number(men)}")
        if unspecified:
            details.append(f"N/I {_format_number(unspecified)}")
        if others:
            details.append(f"Outros {_format_number(others)}")

        bars.append(
            {
                "label": age_range,
                "value": total,
                "display_value": _format_number(total),
                "pct": 0.0,
                "details": " • ".join(details),
                "segments": segments,
            }
        )

    if not bars:
        return [], None

    grand_total = sum(item["value"] for item in bars)
    for item in bars:
        item["pct"] = ((item["value"] / grand_total) * 100) if grand_total > 0 else 0.0
        item["pct_css"] = f"{item['pct']:.1f}"
    return bars, grand_total


def _aggregate_charts(
    charts: dict[str, PublerAnalyticsChart],
    snapshots: list[PublerChartSnapshot],
    *,
    date_from: date,
) -> list[dict]:
    by_chart: dict[str, list[PublerChartSnapshot]] = defaultdict(list)
    for snap in snapshots:
        by_chart[snap.chart_id].append(snap)

    results = []
    for chart_id, chart in charts.items():
        snaps = by_chart.get(chart_id, [])
        if not snaps:
            continue
        localized_title, localized_tooltip = _localize_chart_texts(chart_id, chart.title, chart.tooltip)
        totals_current = [s.total_current for s in snaps if s.total_current is not None]
        totals_previous = [s.total_previous for s in snaps if s.total_previous is not None]
        last_current = [s.last_value_current for s in snaps if s.last_value_current is not None]
        last_previous = [s.last_value_previous for s in snaps if s.last_value_previous is not None]

        series_current = _merge_series([s.current.get("data", []) for s in snaps])
        series_previous = _merge_series([s.previous.get("data", []) for s in snaps])

        total_current = sum(totals_current) if totals_current else None
        total_previous = sum(totals_previous) if totals_previous else None
        last_current_sum = sum(last_current) if last_current else None
        last_previous_sum = sum(last_previous) if last_previous else None

        def _pick_value(total, last, series, *, prefer_last: bool = False, prefer_avg: bool = False):
            if total is not None:
                return total
            if prefer_avg and series:
                return sum(v for _, v in series) / max(len(series), 1)
            if prefer_last and series:
                return series[-1][1]
            if last is not None:
                return last
            if series:
                return sum(v for _, v in series)
            return None

        prefer_last = bool(chart.last_value)
        prefer_avg = bool(chart.show_percentage)
        current_val = _pick_value(total_current, last_current_sum, series_current, prefer_last=prefer_last, prefer_avg=prefer_avg)
        previous_val = _pick_value(total_previous, last_previous_sum, series_previous, prefer_last=prefer_last, prefer_avg=prefer_avg)

        if current_val is None and snaps:
            totals = []
            for snap in snaps:
                val = _sum_nested_values(snap.current)
                if val is not None:
                    totals.append(val)
            current_val = sum(totals) if totals else None
        if previous_val is None and snaps:
            totals = []
            for snap in snaps:
                val = _sum_nested_values(snap.previous)
                if val is not None:
                    totals.append(val)
            previous_val = sum(totals) if totals else None
        chart_type = (chart.chart_type or "").strip().lower()
        breakdown: list[dict] = []
        breakdown_mode = ""
        if chart_type == "horizontal_bar_chart":
            breakdown, current_total = _aggregate_simple_label_breakdown(snaps, source_field="current")
            _, previous_total = _aggregate_simple_label_breakdown(snaps, source_field="previous")
            if breakdown:
                breakdown_mode = "bar"
                current_val = current_total
                if previous_total is not None:
                    previous_val = previous_total
        elif chart_type == "side_by_side_bar_chart":
            breakdown, current_total = _aggregate_demographics_breakdown(snaps, source_field="current")
            _, previous_total = _aggregate_demographics_breakdown(snaps, source_field="previous")
            if breakdown:
                breakdown_mode = "stacked"
                current_val = current_total
                if previous_total is not None:
                    previous_val = previous_total

        trend = _trend(current_val, previous_val)

        spark_values = [v for _, v in series_current]
        spark_start = (series_current[0][0] if series_current else date_from.isoformat())

        results.append(
            {
                "id": chart_id,
                "title": localized_title or chart_id,
                "group_id": chart.group_id or "outros",
                "tooltip": localized_tooltip,
                "type": chart.chart_type,
                "show_percentage": chart.show_percentage,
                "value": current_val,
                "value_prev": previous_val,
                "display_value": _format_number(current_val, chart.show_percentage),
                "display_prev": _format_number(previous_val, chart.show_percentage),
                "trend": trend,
                "spark_values": spark_values,
                "spark_start": spark_start,
                "breakdown": breakdown,
                "breakdown_mode": breakdown_mode,
            }
        )
    return results


def _aggregate_posts(snapshots: Iterable[PublerPostInsightsSnapshot], *, limit: int = 8) -> list[dict]:
    merged: dict[str, dict] = {}

    def _metric_value_from(analytics: dict | None, key: str) -> float | None:
        if not isinstance(analytics, dict):
            return None
        raw = analytics.get(key)
        if isinstance(raw, dict):
            raw = raw.get("value")
        try:
            if raw is None:
                return None
            return float(raw)
        except (TypeError, ValueError):
            return None

    def _calc_engagement(analytics: dict | None) -> float:
        if not isinstance(analytics, dict):
            return 0.0
        parts = [
            _metric_value_from(analytics, "likes"),
            _metric_value_from(analytics, "comments"),
            _metric_value_from(analytics, "shares"),
            _metric_value_from(analytics, "saves"),
            _metric_value_from(analytics, "post_clicks"),
            _metric_value_from(analytics, "link_clicks"),
        ]
        return sum(p for p in parts if p is not None)
    for snap in snapshots:
        payload = snap.data if isinstance(snap.data, dict) else {}
        for post in payload.get("posts", []) or []:
            if not isinstance(post, dict):
                continue
            pid = str(post.get("id") or "")
            if not pid:
                pid = f"{post.get('account_id')}-{post.get('scheduled_at')}"
            analytics = post.get("analytics") or {}
            metric = _metric_value_from(analytics, "engagement")
            if metric is None:
                metric = _calc_engagement(analytics)
            if pid not in merged or metric > (merged[pid].get("metric") or 0):
                merged[pid] = {"raw": post, "metric": metric}

    posts = [item["raw"] for item in merged.values()]

    def _metric_value(p):
        analytics = p.get("analytics") or {}
        metric = _metric_value_from(analytics, "engagement")
        if metric is None:
            metric = _calc_engagement(analytics)
        return metric

    posts_sorted = sorted(posts, key=_metric_value, reverse=True)[:limit]
    output = []
    for post in posts_sorted:
        analytics = post.get("analytics") or {}
        scheduled = post.get("scheduled_at")
        reach = _metric_value_from(analytics, "reach")
        engagement = _metric_value_from(analytics, "engagement")
        if engagement is None:
            engagement = _calc_engagement(analytics)
        likes = _metric_value_from(analytics, "likes")
        comments = _metric_value_from(analytics, "comments")
        shares = _metric_value_from(analytics, "shares")
        output.append(
            {
                "title": (post.get("title") or post.get("text") or "Post").strip(),
                "scheduled_at": scheduled,
                "post_type": post.get("post_type") or "",
                "metrics": [
                    ("Alcance", _format_number(reach)),
                    ("Engajamento", _format_number(engagement)),
                    ("Curtidas", _format_number(likes)),
                    ("Comentários", _format_number(comments)),
                    ("Compart.", _format_number(shares)),
                ],
            }
        )
    return output


def _aggregate_hashtags(snapshots: Iterable[PublerHashtagInsightsSnapshot], *, limit: int = 8) -> list[dict]:
    merged: dict[str, dict] = {}
    for snap in snapshots:
        payload = snap.data if isinstance(snap.data, dict) else {}
        for record in payload.get("records", []) or []:
            if not isinstance(record, dict):
                continue
            tag = (record.get("hashtag") or "").strip()
            if not tag:
                continue
            bucket = merged.setdefault(
                tag,
                {
                    "hashtag": tag,
                    "posts": 0,
                    "reach": 0,
                    "engagement": 0,
                    "likes": 0,
                    "comments": 0,
                    "shares": 0,
                    "saves": 0,
                },
            )
            for key in ("posts", "reach", "engagement", "likes", "comments", "shares", "saves"):
                try:
                    bucket[key] += int(record.get(key) or 0)
                except (TypeError, ValueError):
                    continue

    hashtags = sorted(merged.values(), key=lambda r: r.get("engagement", 0), reverse=True)[:limit]
    output = []
    for record in hashtags:
        output.append(
            {
                "hashtag": record.get("hashtag"),
                "metrics": [
                    ("Posts", _format_number(record.get("posts"))),
                    ("Alcance", _format_number(record.get("reach"))),
                    ("Engajamento", _format_number(record.get("engagement"))),
                ],
            }
        )
    return output


def build_publer_analytics_summary(
    clientes: Iterable,
    *,
    period_days: int,
    date_from: date,
    date_to: date,
    auto_sync: bool = False,
    force_sync: bool = False,
) -> dict:
    clientes = list(clientes)
    if not clientes:
        return {"available": False, "message": "Nenhum cliente selecionado."}

    configs = (
        ClientePublerConfig.objects.filter(cliente__in=clientes, enabled=True)
        .select_related("workspace", "cliente")
    )
    linked_accounts = (
        ClientePublerAccount.objects.filter(config__in=configs)
        .select_related("account", "account__workspace", "config", "config__cliente")
    )

    accounts: list[PublerAccount] = []
    for link in linked_accounts:
        account = link.account
        if not account or not account.workspace_id:
            continue
        if link.config.workspace_id and account.workspace_id != link.config.workspace_id:
            continue
        accounts.append(account)

    # remove duplicados
    accounts = list({acc.id: acc for acc in accounts}.values())

    if not accounts:
        return {"available": False, "message": "Nenhuma conta Publer vinculada aos clientes selecionados."}

    workspaces = {acc.workspace_id: acc.workspace for acc in accounts if acc.workspace_id}

    charts_by_workspace: dict[int, list[PublerAnalyticsChart]] = {}
    charts_dict: dict[str, PublerAnalyticsChart] = {}

    for ws in workspaces.values():
        charts = list_workspace_charts(ws, force=force_sync) if (auto_sync or force_sync) else list(PublerAnalyticsChart.objects.filter(workspace=ws))
        if not charts and (auto_sync or force_sync):
            charts = list_workspace_charts(ws, force=True)
        charts_by_workspace[ws.id] = charts
        for chart in charts:
            charts_dict.setdefault(chart.chart_id, chart)

    if auto_sync or force_sync:
        for account in accounts:
            chart_ids = [c.chart_id for c in charts_by_workspace.get(account.workspace_id, [])]
            if not chart_ids:
                continue
            sync_chart_snapshots(
                account,
                chart_ids,
                date_from=date_from,
                date_to=date_to,
                period_days=period_days,
                force=force_sync,
            )
            sync_post_insights(
                account,
                date_from=date_from,
                date_to=date_to,
                period_days=period_days,
                force=force_sync,
            )
            sync_hashtag_insights(
                account,
                date_from=date_from,
                date_to=date_to,
                period_days=period_days,
                force=force_sync,
            )

    snapshots = list(
        PublerChartSnapshot.objects.filter(
            account__in=accounts,
            period_days=period_days,
            date_from=date_from,
            date_to=date_to,
        )
    )

    posts_snaps = list(
        PublerPostInsightsSnapshot.objects.filter(
            account__in=accounts,
            period_days=period_days,
            date_from=date_from,
            date_to=date_to,
        )
    )
    hashtags_snaps = list(
        PublerHashtagInsightsSnapshot.objects.filter(
            account__in=accounts,
            period_days=period_days,
            date_from=date_from,
            date_to=date_to,
        )
    )

    charts = _aggregate_charts(charts_dict, snapshots, date_from=date_from)

    group_labels = {
        "growth": "Crescimento",
        "insights": "Desempenho",
        "demographics": "Demografia",
        "outros": "Outros",
    }

    groups = defaultdict(list)
    for chart in charts:
        groups[chart["group_id"]].append(chart)

    group_list = []
    for group_id, items in groups.items():
        group_list.append(
            {
                "id": group_id,
                "label": group_labels.get(group_id, group_id.title()),
                "charts": sorted(items, key=lambda c: c["title"]),
            }
        )

    updated_at = None
    if snapshots:
        updated_at = max((snap.synced_at for snap in snapshots if snap.synced_at), default=None)

    return {
        "available": bool(charts),
        "accounts_count": len(accounts),
        "groups": sorted(group_list, key=lambda g: g["label"]),
        "updated_at": updated_at,
        "top_posts": _aggregate_posts(posts_snaps),
        "top_hashtags": _aggregate_hashtags(hashtags_snaps),
        "message": "" if charts else "Nenhum dado de analytics disponível ainda.",
    }
