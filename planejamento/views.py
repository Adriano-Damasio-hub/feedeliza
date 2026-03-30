from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
import calendar
from typing import Any

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.contenttypes.models import ContentType
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.html import strip_tags
from django.utils import timezone
from django.views.decorators.http import require_POST

from clientes.models import Cliente, ClienteUser
from carrossel.models import (
    Carousel,
    CarouselPage,
    CarouselPageSlotSelection,
    CarouselPageSlotUpload,
)
from wordpress.models import WPPost, WPPostCarouselLink

from .models import PlanningItem


MONTH_NAMES_PT = [
    "Janeiro",
    "Fevereiro",
    "Março",
    "Abril",
    "Maio",
    "Junho",
    "Julho",
    "Agosto",
    "Setembro",
    "Outubro",
    "Novembro",
    "Dezembro",
]

APPROVAL_LABELS_PT = {
    "approved": "Aprovado",
    "rejected": "Rejeitado",
    "redo": "Refazer",
    "pending": "Pendente",
}
APPROVAL_ORDER = ("pending", "approved", "redo", "rejected")
APPROVAL_FILTER_LABELS = {
    "pending": "Pendentes",
    "approved": "Aprovados",
    "redo": "Refazer",
    "rejected": "Rejeitados",
}


def _safe_media_url(media_field) -> str:
    try:
        if media_field and getattr(media_field, "name", ""):
            return media_field.url
    except Exception:
        return ""
    return ""


def _clean_text(value: str | None, *, max_len: int = 0) -> str:
    if not value:
        return ""
    text = strip_tags(value or "")
    text = " ".join(text.split()).strip()
    if max_len and len(text) > max_len:
        return text[: max_len - 1].rstrip() + "…"
    return text


def _get_clientes_visiveis_para_usuario(user):
    if not user or not getattr(user, "is_authenticated", False):
        return Cliente.objects.none()
    if user.is_staff:
        return Cliente.objects.all().order_by("nome", "id")

    cid = getattr(user, "cliente_id", None)
    if cid:
        return Cliente.objects.filter(id=cid).order_by("nome", "id")

    cliente_obj = getattr(user, "cliente", None)
    if cliente_obj is not None and getattr(cliente_obj, "id", None):
        return Cliente.objects.filter(id=cliente_obj.id).order_by("nome", "id")

    if hasattr(user, "clientes"):
        try:
            return user.clientes.all().order_by("nome", "id")
        except Exception:
            pass

    return (
        Cliente.objects.filter(memberships__user=user, memberships__ativo=True, ativo=True)
        .distinct()
        .order_by("nome", "id")
    )


def _user_can_access_cliente(user, cliente_id: int | None) -> bool:
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if user.is_staff:
        return True
    if not cliente_id:
        return False
    if getattr(user, "cliente_id", None) == cliente_id:
        return True
    if getattr(getattr(user, "cliente", None), "id", None) == cliente_id:
        return True
    return ClienteUser.objects.filter(user=user, cliente_id=cliente_id, ativo=True, cliente__ativo=True).exists()


def _resolve_target(target_type: str, target_id: int):
    if target_type == PlanningItem.KIND_POST:
        obj = get_object_or_404(WPPost.objects.select_related("cliente"), pk=target_id)
        cliente = obj.cliente
        title = (obj.title or "").strip() or f"Artigo sem título (ID {obj.id})"
        url = reverse("wordpress:post_edit", kwargs={"post_id": obj.id})
        return obj, cliente, title, url

    if target_type == PlanningItem.KIND_CAROUSEL:
        obj = get_object_or_404(Carousel.objects.select_related("cliente", "tipo"), pk=target_id)
        cliente = obj.cliente or getattr(obj.tipo, "cliente", None)
        cover = CarouselPage.objects.filter(carousel_id=obj.id, index=0).only("titulo").first()
        title = (getattr(cover, "titulo", "") or "").strip()
        if not title:
            tipo_nome = getattr(getattr(obj, "tipo", None), "nome", None)
            title = f"Post • {tipo_nome}" if tipo_nome else f"Post sem título (ID {obj.id})"
        url = reverse("carrossel:preview_id", kwargs={"carrossel_id": obj.id})
        return obj, cliente, title, url

    return None, None, "", ""


def _parse_date(raw: str | None):
    if not raw:
        return None
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError:
        return None


def _parse_time(raw: str | None):
    if not raw:
        return None
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(raw, fmt).time()
        except ValueError:
            continue
    return None


@login_required
def planejamento_calendar(request):
    clientes_qs = _get_clientes_visiveis_para_usuario(request.user)
    clientes = list(clientes_qs)
    allowed_ids = [c.id for c in clientes]

    raw_cliente_id = (request.GET.get("cliente_id") or "").strip()
    selected_cliente_id = int(raw_cliente_id) if raw_cliente_id.isdigit() else None
    if selected_cliente_id and selected_cliente_id not in allowed_ids:
        selected_cliente_id = None

    target_clientes = [c for c in clientes if (not selected_cliente_id or c.id == selected_cliente_id)]

    raw_date = (request.GET.get("date") or "").strip()
    selected_date = _parse_date(raw_date) or timezone.localdate()
    selected_approval = (request.GET.get("approval") or "").strip().lower()
    if selected_approval not in set(APPROVAL_ORDER):
        selected_approval = ""

    raw_month = (request.GET.get("month") or "").strip()
    month_date = None
    if raw_month:
        try:
            month_date = datetime.strptime(raw_month, "%Y-%m").date()
        except ValueError:
            month_date = None
    if not month_date:
        month_date = selected_date.replace(day=1)
    month_label = f"{MONTH_NAMES_PT[month_date.month - 1]} {month_date.year}"

    # Semana inicia no domingo para refletir a ordenação visual do calendário.
    cal = calendar.Calendar(firstweekday=6)
    weeks = cal.monthdatescalendar(month_date.year, month_date.month)
    grid_start = weeks[0][0]
    grid_end = weeks[-1][-1]

    items_qs = PlanningItem.objects.filter(cliente__in=target_clientes)
    items_range = list(
        items_qs.filter(planned_date__gte=grid_start, planned_date__lte=grid_end)
        .select_related("cliente", "content_type")
        .order_by("planned_time", "id")
    )

    def _build_map(items):
        post_ids = [i.object_id for i in items if i.kind == PlanningItem.KIND_POST]
        carousel_ids = [i.object_id for i in items if i.kind == PlanningItem.KIND_CAROUSEL]
        posts = {p.id: p for p in WPPost.objects.filter(id__in=post_ids).select_related("cliente")}
        carousels = {c.id: c for c in Carousel.objects.filter(id__in=carousel_ids).select_related("tipo", "cliente")}
        links = {}
        covers = {}
        carousel_first_images = {}
        post_primary_carousel = {}
        candidate_carousel_ids = set(carousel_ids)
        if post_ids:
            post_links_qs = (
                WPPostCarouselLink.objects.filter(post_id__in=post_ids)
                .order_by("post_id", "-is_primary", "-created_at")
            )
            for link in post_links_qs:
                if link.post_id not in post_primary_carousel:
                    post_primary_carousel[link.post_id] = link.carousel_id
                candidate_carousel_ids.add(link.carousel_id)
        if carousel_ids:
            links_qs = (
                WPPostCarouselLink.objects.filter(carousel_id__in=carousel_ids)
                .select_related("post")
                .order_by("-is_primary", "-created_at")
            )
            for link in links_qs:
                if link.carousel_id not in links:
                    links[link.carousel_id] = link.post
        if candidate_carousel_ids:
            cover_rows = CarouselPage.objects.filter(carousel_id__in=candidate_carousel_ids, index=0).only(
                "carousel_id",
                "titulo",
                "subtitulo",
                "texto",
                "foto",
            )
            for cover in cover_rows:
                covers[cover.carousel_id] = cover
                if cover.carousel_id not in carousel_first_images:
                    thumb = _safe_media_url(getattr(cover, "foto", None))
                    if thumb:
                        carousel_first_images[cover.carousel_id] = thumb

            upload_rows = (
                CarouselPageSlotUpload.objects.filter(page__carousel_id__in=candidate_carousel_ids)
                .select_related("page")
                .order_by("page__carousel_id", "page__index", "id")
            )
            for upload in upload_rows:
                cid = upload.page.carousel_id
                if cid in carousel_first_images:
                    continue
                thumb = _safe_media_url(getattr(upload, "image", None))
                if thumb:
                    carousel_first_images[cid] = thumb

            selection_rows = (
                CarouselPageSlotSelection.objects.filter(page__carousel_id__in=candidate_carousel_ids)
                .select_related("page", "asset")
                .order_by("page__carousel_id", "page__index", "id")
            )
            for selection in selection_rows:
                cid = selection.page.carousel_id
                if cid in carousel_first_images:
                    continue
                thumb = _safe_media_url(getattr(selection.asset, "image", None))
                if thumb:
                    carousel_first_images[cid] = thumb

        return posts, carousels, links, covers, carousel_first_images, post_primary_carousel

    (
        posts_map,
        carousels_map,
        carousel_post_map,
        carousel_cover_map,
        carousel_first_images_map,
        post_primary_carousel_map,
    ) = _build_map(items_range)

    def _serialize(item: PlanningItem) -> dict[str, Any]:
        if item.kind == PlanningItem.KIND_POST:
            post = posts_map.get(item.object_id)
            title = (getattr(post, "title", "") or "").strip() or f"Artigo sem título (ID {item.object_id})"
            approval_status = (getattr(post, "approval_status", "") or "").strip()
            url = reverse("wordpress:post_edit", kwargs={"post_id": item.object_id})
            kind_label = "Artigo"
            thumb_url = _safe_media_url(getattr(post, "featured_image", None))
            if not thumb_url:
                thumb_url = (getattr(post, "featured_image_url", "") or "").strip()
            if not thumb_url:
                primary_carousel_id = post_primary_carousel_map.get(item.object_id)
                if primary_carousel_id:
                    thumb_url = carousel_first_images_map.get(primary_carousel_id, "")
            summary = _clean_text(
                getattr(post, "excerpt", None) or getattr(post, "content", None),
                max_len=420,
            )
        else:
            car = carousels_map.get(item.object_id)
            linked_post = carousel_post_map.get(item.object_id)
            cover = carousel_cover_map.get(item.object_id)
            title = (getattr(linked_post, "title", "") or "").strip()
            if not title:
                title = (getattr(cover, "titulo", "") or "").strip()
            if not title:
                tipo_nome = getattr(getattr(car, "tipo", None), "nome", None)
                title = f"Post • {tipo_nome}" if tipo_nome else f"Post sem título (ID {item.object_id})"
            approval_status = (getattr(car, "approval_status", "") or "").strip()
            url = reverse("carrossel:preview_id", kwargs={"carrossel_id": item.object_id})
            kind_label = "Post"
            thumb_url = _safe_media_url(getattr(linked_post, "featured_image", None))
            if not thumb_url:
                thumb_url = (getattr(linked_post, "featured_image_url", "") or "").strip()
            if not thumb_url:
                thumb_url = carousel_first_images_map.get(item.object_id, "")
            summary = _clean_text(
                (getattr(cover, "subtitulo", "") or "").strip()
                or (getattr(cover, "texto", "") or "").strip()
                or getattr(linked_post, "excerpt", None)
                or getattr(linked_post, "content", None),
                max_len=420,
            )

        planned_time = item.planned_time.strftime("%H:%M") if item.planned_time else ""
        approval_status = approval_status if approval_status in APPROVAL_LABELS_PT else "pending"
        approval_label = APPROVAL_LABELS_PT[approval_status]
        return {
            "id": item.id,
            "kind": item.kind,
            "kind_label": kind_label,
            "title": title,
            "summary": summary,
            "thumb_url": thumb_url,
            "cliente": item.cliente.nome if item.cliente else "—",
            "planned_time": planned_time,
            "url": url,
            "approval_status": approval_status,
            "approval_label": approval_label,
        }

    all_serialized: list[tuple[Any, dict[str, Any]]] = []
    for item in items_range:
        if not item.planned_date:
            continue
        all_serialized.append((item.planned_date, _serialize(item)))

    approval_totals = defaultdict(int)
    for _day, row in all_serialized:
        approval_totals[row["approval_status"]] += 1

    filtered_serialized = all_serialized
    if selected_approval:
        filtered_serialized = [entry for entry in all_serialized if entry[1]["approval_status"] == selected_approval]

    items_by_date: dict = {}
    for day, row in filtered_serialized:
        items_by_date.setdefault(day, []).append(row)

    for day_items in items_by_date.values():
        day_items.sort(key=lambda i: (i["planned_time"] == "", i["planned_time"] or "", i["id"]))

    month_items_total_count = len(all_serialized)
    month_items_count = len(filtered_serialized)
    selected_date_items_count = len(items_by_date.get(selected_date, []))
    selected_date_items = list(items_by_date.get(selected_date, []))

    kind_counter = defaultdict(int)
    approval_counter = defaultdict(int)
    for day_items in items_by_date.values():
        for entry in day_items:
            kind_counter[entry["kind"]] += 1
            approval_counter[(entry["approval_status"] or "pending")] += 1

    month_days_total = calendar.monthrange(month_date.year, month_date.month)[1]
    month_days_with_items = 0
    max_items_in_day = 0
    for week in weeks:
        for day in week:
            if day.month != month_date.month:
                continue
            count = len(items_by_date.get(day, []))
            if count > 0:
                month_days_with_items += 1
            if count > max_items_in_day:
                max_items_in_day = count

    upcoming_items = []
    for week in weeks:
        for day in week:
            if day.month != month_date.month or day < selected_date:
                continue
            for entry in items_by_date.get(day, []):
                if len(upcoming_items) >= 8:
                    break
                upcoming_items.append(
                    {
                        **entry,
                        "planned_date": day,
                    }
                )
            if len(upcoming_items) >= 8:
                break
        if len(upcoming_items) >= 8:
            break

    editorial_summary = {
        "articles_count": kind_counter.get(PlanningItem.KIND_POST, 0),
        "posts_count": kind_counter.get(PlanningItem.KIND_CAROUSEL, 0),
        "approved_count": approval_counter.get("approved", 0),
        "pending_count": approval_counter.get("pending", 0),
        "rejected_count": approval_counter.get("rejected", 0),
        "redo_count": approval_counter.get("redo", 0),
        "month_days_total": month_days_total,
        "month_days_with_items": month_days_with_items,
        "month_days_empty": max(month_days_total - month_days_with_items, 0),
        "max_items_in_day": max_items_in_day,
        "without_date_count": items_qs.filter(planned_date__isnull=True).count(),
        "occupied_pct": round((month_days_with_items / month_days_total) * 100) if month_days_total else 0,
    }
    approval_filters = [
        {
            "value": "",
            "label": "Todos",
            "count": month_items_total_count,
        }
    ]
    for key in APPROVAL_ORDER:
        approval_filters.append(
            {
                "value": key,
                "label": APPROVAL_FILTER_LABELS[key],
                "count": approval_totals.get(key, 0),
            }
        )

    calendar_weeks = []
    for week in weeks:
        week_days = []
        for day in week:
            day_items = items_by_date.get(day, [])
            day_count = len(day_items)
            density = "is-empty"
            if day_count > 0:
                if max_items_in_day <= 1:
                    density = "is-busy"
                else:
                    ratio = day_count / max_items_in_day
                    if ratio >= 0.75:
                        density = "is-busy"
                    elif ratio >= 0.4:
                        density = "is-medium"
                    else:
                        density = "is-light"
            week_days.append(
                {
                    "date": day,
                    "in_month": day.month == month_date.month,
                    "is_today": day == timezone.localdate(),
                    "is_selected": day == selected_date,
                    "items": day_items,
                    "items_count": day_count,
                    "density_class": density,
                }
            )
        calendar_weeks.append(week_days)

    prev_month = (month_date - timedelta(days=1)).replace(day=1)
    next_month = (month_date.replace(day=28) + timedelta(days=4)).replace(day=1)

    return render(
        request,
        "planejamento/calendar.html",
        {
            "clientes": clientes,
            "selected_cliente_id": selected_cliente_id,
            "selected_date": selected_date,
            "month_date": month_date,
            "month_label": month_label,
            "prev_month": prev_month,
            "next_month": next_month,
            "selected_approval": selected_approval,
            "approval_filters": approval_filters,
            "calendar_weeks": calendar_weeks,
            "month_items_count": month_items_count,
            "month_items_total_count": month_items_total_count,
            "selected_date_items_count": selected_date_items_count,
            "selected_date_items": selected_date_items,
            "editorial_summary": editorial_summary,
            "upcoming_items": upcoming_items,
        },
    )


@login_required
@require_POST
def planejamento_move(request):
    raw_id = (request.POST.get("planning_id") or "").strip()
    raw_date = (request.POST.get("planned_date") or "").strip()
    planning_id = int(raw_id) if raw_id.isdigit() else 0
    planned_date = _parse_date(raw_date)

    if not planning_id or not planned_date:
        return JsonResponse({"ok": False, "error": "Dados inválidos."}, status=400)

    item = get_object_or_404(PlanningItem, pk=planning_id)

    if not _user_can_access_cliente(request.user, item.cliente_id):
        return JsonResponse({"ok": False, "error": "Sem permissão."}, status=403)

    item.planned_date = planned_date
    item.updated_by = request.user
    item.save(update_fields=["planned_date", "updated_by", "updated_at"])

    return JsonResponse({"ok": True, "planned_date": planned_date.isoformat()})


@login_required
@require_POST
def planejamento_set(request):
    target_type = (request.POST.get("target_type") or "").strip().lower()
    raw_target_id = (request.POST.get("target_id") or "").strip()
    target_id = int(raw_target_id) if raw_target_id.isdigit() else 0

    if target_type not in {PlanningItem.KIND_POST, PlanningItem.KIND_CAROUSEL} or not target_id:
        messages.error(request, "Destino inválido para planejamento.")
        return redirect(request.META.get("HTTP_REFERER") or "/")

    target, cliente, _title, _url = _resolve_target(target_type, target_id)
    if not target or not cliente:
        messages.error(request, "Item não encontrado para planejamento.")
        return redirect(request.META.get("HTTP_REFERER") or "/")

    if not _user_can_access_cliente(request.user, cliente.id):
        return HttpResponseForbidden("Você não possui acesso a este cliente.")

    planned_date = _parse_date(request.POST.get("planned_date"))
    planned_time = _parse_time(request.POST.get("planned_time"))
    clear = (request.POST.get("clear") or "").strip() == "1"

    ct = ContentType.objects.get_for_model(target, for_concrete_model=False)
    existing = PlanningItem.objects.filter(content_type=ct, object_id=target.id).first()

    if clear or (not planned_date and not planned_time):
        if existing:
            existing.delete()
            messages.success(request, "Planejamento removido.")
        else:
            messages.info(request, "Nenhum planejamento para remover.")
        return redirect(request.META.get("HTTP_REFERER") or "/")

    if existing:
        existing.planned_date = planned_date
        existing.planned_time = planned_time
        existing.updated_by = request.user
        existing.cliente = cliente
        existing.kind = target_type
        existing.save(update_fields=["planned_date", "planned_time", "updated_by", "cliente", "kind", "updated_at"])
        messages.success(request, "Planejamento atualizado.")
    else:
        PlanningItem.objects.create(
            content_type=ct,
            object_id=target.id,
            kind=target_type,
            cliente=cliente,
            planned_date=planned_date,
            planned_time=planned_time,
            created_by=request.user,
            updated_by=request.user,
        )
        messages.success(request, "Planejamento salvo.")

    return redirect(request.META.get("HTTP_REFERER") or "/")
