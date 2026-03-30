from __future__ import annotations

import json
from datetime import datetime, time as dt_time, timedelta
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.contenttypes.models import ContentType
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_POST, require_GET

from carrossel.helpers import _get_placid_images_for_carousel
from carrossel.models import Carousel, CarouselAuditLog
from planejamento.models import PlanningItem

from .models import (
    PublerWorkspace,
    PublerAccount,
    ClientePublerConfig,
    ClientePublerAccount,
)
from .services import (
    sync_workspaces,
    sync_accounts,
    PublerAPIError,
    publer_upload_many_media_from_urls,
    publer_create_posts_job,
    publer_job_status,
)


def staff_required(view_func):
    return user_passes_test(lambda u: u.is_authenticated and u.is_staff)(view_func)


def _get_cliente_model():
    try:
        from clientes.models import Cliente  # type: ignore
    except Exception as e:
        raise RuntimeError("Model Cliente não encontrado (app clientes indisponível).") from e
    return Cliente


def _get_request_data(request) -> Dict[str, Any]:
    """
    Suporta:
      - form-encoded (request.POST)
      - JSON (Content-Type: application/json)
    """
    if request.method in ("POST", "PUT", "PATCH"):
        ctype = (request.headers.get("Content-Type") or "").lower()
        if "application/json" in ctype:
            try:
                body = request.body.decode("utf-8") if request.body else ""
                return json.loads(body) if body else {}
            except Exception:
                return {}
    return dict(request.POST.items())


def _norm_provider(v: Optional[str]) -> Optional[str]:
    if not v:
        return None
    v = (v or "").strip().lower()
    aliases = {
        "ig": "instagram",
        "insta": "instagram",
        "instagram_business": "instagram",
        "fb": "facebook",
        "face": "facebook",
    }
    return aliases.get(v, v)


def _collect_carousel_image_urls(request, carousel: Carousel) -> List[str]:
    """
    Coleta URLs das imagens do Placid persistidas no banco:
      Carousel.raw_json["_placid_images"]
    """
    urls: List[str] = []
    images = _get_placid_images_for_carousel(request, carousel.id)
    if not isinstance(images, list):
        return urls

    # Mantém ordem por índice quando disponível.
    normalized: List[dict] = [item for item in images if isinstance(item, dict)]
    normalized.sort(key=lambda item: int(item.get("indice", 999999)) if str(item.get("indice", "")).lstrip("-").isdigit() else 999999)
    for info in normalized:
        u = (info.get("image_url") or info.get("url") or "").strip()
        if u:
            urls.append(u)

    return urls


def _resolve_carousel_wordpress_link(carousel: Carousel) -> Optional[str]:
    """
    Retorna o link do artigo WordPress vinculado ao carrossel (quando houver).
    Prioriza vínculos primários.
    """
    try:
        rel = (
            carousel.wordpress_links.select_related("post")
            .order_by("-is_primary", "-created_at", "-id")
            .first()
        )
    except Exception:
        return None

    if not rel or not getattr(rel, "post", None):
        return None

    wp_link = (getattr(rel.post, "wp_link", "") or "").strip()
    return wp_link or None


def _get_cliente_from_carousel_or_session(request, carousel: Carousel):
    cliente = getattr(carousel, "cliente", None)
    if cliente is not None:
        return cliente

    cliente_id = request.session.get("active_cliente_id")
    if cliente_id:
        ClienteModel = _get_cliente_model()
        return get_object_or_404(ClienteModel, pk=cliente_id)

    return None


def _resolve_workspace_and_account_for_carousel(
    request,
    carousel: Carousel,
    data: Dict[str, Any],
) -> Tuple[Optional[str], Optional[str], Dict[str, Any]]:
    """
    Retorna (workspace_publer_id, account_publer_id, debug)
    """
    debug: Dict[str, Any] = {"source": None}

    req_workspace = (data.get("workspace_id") or request.headers.get("Publer-Workspace-Id") or "").strip()
    req_account = (data.get("account_id") or request.headers.get("Publer-Account-Id") or "").strip()
    provider = _norm_provider(data.get("provider") or data.get("social_provider") or data.get("rede"))

    if req_workspace and req_account:
        debug["source"] = "request_override"
        debug["workspace_id"] = req_workspace
        debug["account_id"] = req_account
        debug["provider"] = provider
        return req_workspace, req_account, debug

    cliente = _get_cliente_from_carousel_or_session(request, carousel)
    if cliente is None:
        debug["source"] = "no_cliente"
        return None, None, debug

    config = getattr(cliente, "publer_config", None)
    if config is None:
        config, _ = ClientePublerConfig.objects.get_or_create(cliente=cliente)

    config = ClientePublerConfig.objects.select_related("workspace").filter(pk=config.pk).first()
    if not config or not config.workspace:
        debug["source"] = "cliente_without_workspace"
        debug["cliente_id"] = getattr(cliente, "id", None)
        return None, None, debug

    workspace_publer_id = (getattr(config.workspace, "publer_id", None) or "").strip()
    if not workspace_publer_id:
        debug["source"] = "workspace_without_publer_id"
        debug["cliente_id"] = getattr(cliente, "id", None)
        return None, None, debug

    # se veio só account no request, aceita e segue
    if req_account:
        debug["source"] = "request_account_only"
        debug["workspace_id"] = workspace_publer_id
        debug["account_id"] = req_account
        debug["provider"] = provider
        return workspace_publer_id, req_account, debug

    qs = ClientePublerAccount.objects.select_related("account", "account__workspace").filter(config=config)
    if config.workspace_id:
        qs = qs.filter(account__workspace=config.workspace)

    chosen: Optional[ClientePublerAccount] = None
    if provider:
        chosen = qs.filter(provider=provider).first()
        debug["provider_requested"] = provider

    if chosen is None:
        chosen = qs.filter(is_default=True).first()

    if chosen is None:
        chosen = qs.first()

    if chosen and chosen.account:
        acc = chosen.account
        acc_id = (getattr(acc, "publer_id", None) or "").strip()
        ws = getattr(acc, "workspace", None)
        ws_id = (getattr(ws, "publer_id", None) or "").strip() if ws else workspace_publer_id

        if ws_id and acc_id:
            debug["source"] = "cliente_linked_account"
            debug["workspace_id"] = ws_id
            debug["account_id"] = acc_id
            debug["provider"] = getattr(chosen, "provider", None)
            debug["is_default"] = getattr(chosen, "is_default", None)
            return ws_id, acc_id, debug

    debug["source"] = "cliente_no_accounts"
    debug["cliente_id"] = getattr(cliente, "id", None)
    debug["workspace_id"] = workspace_publer_id
    return None, None, debug


def _extract_job_id(payload: Any) -> Optional[str]:
    """
    Cobertura ampla para respostas:
      - {"job_id": "..."}
      - {"data": {"job_id": "..."}}
      - {"success": true, "data": {"job_id": "..."}}
    """
    if not isinstance(payload, dict):
        return None
    if payload.get("job_id"):
        return str(payload["job_id"])
    data = payload.get("data")
    if isinstance(data, dict) and data.get("job_id"):
        return str(data["job_id"])
    if payload.get("id"):
        return str(payload["id"])
    return None


def _autofill_publish_planning_if_empty(request, carousel: Carousel) -> tuple[bool, str]:
    """
    Preenche planejamento do carrossel com data/hora atuais quando ainda está vazio.
    Retorna (autofilled, reason).
    """
    cliente = getattr(carousel, "cliente", None) or getattr(getattr(carousel, "tipo", None), "cliente", None)
    if not cliente:
        return False, "cliente_not_found"

    ct = ContentType.objects.get_for_model(carousel, for_concrete_model=False)
    planning = PlanningItem.objects.filter(content_type=ct, object_id=carousel.id).first()
    if planning and (planning.planned_date or planning.planned_time):
        return False, "already_planned"

    actor = request.user if getattr(request, "user", None) and request.user.is_authenticated else None
    now = timezone.localtime()
    planned_date = now.date()
    planned_time = now.time().replace(second=0, microsecond=0)

    if planning is None:
        PlanningItem.objects.create(
            content_type=ct,
            object_id=carousel.id,
            kind=PlanningItem.KIND_CAROUSEL,
            cliente=cliente,
            planned_date=planned_date,
            planned_time=planned_time,
            created_by=actor,
            updated_by=actor,
        )
        return True, "created"

    planning.kind = PlanningItem.KIND_CAROUSEL
    planning.cliente = cliente
    planning.planned_date = planned_date
    planning.planned_time = planned_time
    planning.updated_by = actor
    planning.save(
        update_fields=[
            "kind",
            "cliente",
            "planned_date",
            "planned_time",
            "updated_by",
            "updated_at",
        ]
    )
    return True, "updated"


def _resolve_carousel_scheduled_at_from_planning(carousel: Carousel) -> tuple[Optional[str], str]:
    """
    Retorna scheduled_at ISO8601 a partir do planejamento do carrossel quando estiver no futuro.
    Se o horário estiver muito próximo, ajusta para >= agora + 1 minuto.
    """
    planning = PlanningItem.get_for_target(carousel)
    if not planning:
        return None, "planning_not_found"

    planned_dt = planning.planned_datetime()
    reason = "planning_future"
    if not planned_dt:
        if planning.planned_date:
            default_time = planning.planned_time or dt_time(hour=9, minute=0)
            naive_dt = datetime.combine(planning.planned_date, default_time)
            planned_dt = timezone.make_aware(naive_dt, timezone.get_current_timezone())
            reason = "planning_date_only_default_time"
        elif planning.planned_time:
            naive_dt = datetime.combine(timezone.localdate(), planning.planned_time)
            planned_dt = timezone.make_aware(naive_dt, timezone.get_current_timezone())
            reason = "planning_time_only_today"
        else:
            return None, "planning_incomplete"

    now = timezone.now()
    if planned_dt <= now:
        return None, "planning_not_future"

    min_future = now + timedelta(minutes=1)
    if planned_dt < min_future:
        planned_dt = min_future
        reason = "planning_adjusted_min_future"

    return planned_dt.isoformat(), reason


def _unwrap_job_status(payload: dict) -> dict:
    """
    job_status normalmente vem como {"success": true, "data": {...}}.
    Retorna sempre o dict do "data" quando existir.
    """
    data = payload.get("data")
    if isinstance(data, dict):
        return data
    return payload


def _normalize_status(s: Optional[str]) -> str:
    s = (s or "").strip().lower()
    # normaliza variações
    if s == "complete":
        return "completed"
    return s


def _status_done(s: str) -> bool:
    return s in ("completed", "failed", "error", "canceled", "cancelled")


def _extract_failures(job_data: dict) -> Any:
    """
    Extrai failures quando existir:
      data.result.payload.failures
    """
    result = job_data.get("result")
    if isinstance(result, dict):
        payload = result.get("payload")
        if isinstance(payload, dict) and payload.get("failures") is not None:
            return payload.get("failures")
    return None


@login_required
@staff_required
def cliente_publer_config(request, cliente_id: int):
    Cliente = _get_cliente_model()
    cliente = get_object_or_404(Cliente, pk=cliente_id)
    config, _ = ClientePublerConfig.objects.get_or_create(cliente=cliente)

    def _build_provider_blocks(accounts_qs, linked_qs):
        accounts_list = list(accounts_qs)
        accounts_by_provider = defaultdict(list)
        for a in accounts_list:
            provider_key = _norm_provider((a.provider or "").strip()) or ""
            accounts_by_provider[provider_key].append(a)

        linked_map = {la.provider: la for la in linked_qs}

        base = list(getattr(ClientePublerAccount, "PROVIDER_CHOICES", ()))
        known_codes = {c for c, _ in base}

        blocks = []
        for code, label in base:
            blocks.append({
                "code": code,
                "label": label,
                "accounts": accounts_by_provider.get(code, []),
                "linked": linked_map.get(code),
                "linked_account_id": (linked_map.get(code).account_id if linked_map.get(code) else None),
            })

        for code in sorted([c for c in accounts_by_provider.keys() if c and c not in known_codes]):
            blocks.append({
                "code": code,
                "label": code.replace("_", " ").title(),
                "accounts": accounts_by_provider.get(code, []),
                "linked": linked_map.get(code),
                "linked_account_id": (linked_map.get(code).account_id if linked_map.get(code) else None),
            })

        return blocks

    def _reload_context():
        workspaces_qs = PublerWorkspace.objects.all().order_by("name", "publer_id")

        accounts_qs = PublerAccount.objects.none()
        if config.workspace_id:
            accounts_qs = (
                PublerAccount.objects
                .filter(workspace=config.workspace)
                .order_by("provider", "name", "publer_id")
            )

        linked_qs = (
            ClientePublerAccount.objects
            .filter(config=config)
            .select_related("account", "account__workspace")
        )
        if config.workspace_id:
            linked_qs = linked_qs.filter(account__workspace=config.workspace)
        else:
            linked_qs = linked_qs.none()

        provider_blocks = _build_provider_blocks(accounts_qs, linked_qs)

        return {
            "cliente": cliente,
            "config": config,
            "workspaces": workspaces_qs,
            "accounts": accounts_qs,
            "linked_accounts": linked_qs,
            "provider_blocks": provider_blocks,
            "obj": cliente,
            "workspace_list": workspaces_qs,
            "accounts_list": accounts_qs,
        }

    if request.method == "POST":
        action = (request.POST.get("action") or "").strip()

        if action == "sync_workspaces":
            try:
                synced = sync_workspaces()
                messages.success(request, f"Workspaces sincronizados: {len(synced)}.")
            except PublerAPIError as e:
                messages.error(request, f"Erro ao sincronizar workspaces: {e}")
            return render(request, "publer/cliente_config.html", _reload_context())

        if action == "save_workspace":
            ws_publer_id = (request.POST.get("workspace_publer_id") or "").strip()

            if not ws_publer_id:
                removed, _ = ClientePublerAccount.objects.filter(config=config).delete()
                config.workspace = None
                config.save()
                if removed:
                    messages.success(request, f"Workspace removido deste cliente. {removed} vínculo(s) limpo(s).")
                else:
                    messages.success(request, "Workspace removido deste cliente.")
                return render(request, "publer/cliente_config.html", _reload_context())

            ws = PublerWorkspace.objects.filter(publer_id=ws_publer_id).first()
            if not ws:
                messages.error(request, "Workspace inválido (sincronize workspaces primeiro).")
                return render(request, "publer/cliente_config.html", _reload_context())

            previous_workspace_id = config.workspace_id
            config.workspace = ws
            config.save()
            if previous_workspace_id and previous_workspace_id != ws.id:
                removed, _ = ClientePublerAccount.objects.filter(config=config).delete()
                if removed:
                    messages.info(request, f"Workspace alterado: {removed} vínculo(s) antigos foram removidos.")
            messages.success(request, f"Workspace selecionado: {ws.name or ws.publer_id}")
            return render(request, "publer/cliente_config.html", _reload_context())

        if action == "sync_accounts":
            if not config.workspace_id:
                messages.error(request, "Selecione um workspace antes de sincronizar contas.")
                return render(request, "publer/cliente_config.html", _reload_context())

            try:
                synced = sync_accounts(config.workspace.publer_id)
                messages.success(request, f"Contas sincronizadas: {len(synced)}.")
            except PublerAPIError as e:
                messages.error(request, f"Erro ao sincronizar contas: {e}")
            return render(request, "publer/cliente_config.html", _reload_context())

        if action == "link_account":
            if not config.workspace_id:
                messages.error(request, "Selecione um workspace antes de vincular contas.")
                return render(request, "publer/cliente_config.html", _reload_context())

            provider = _norm_provider((request.POST.get("provider") or "").strip())
            raw_account_id = (request.POST.get("account_id") or "").strip()

            if not provider:
                messages.error(request, "Provider inválido.")
                return render(request, "publer/cliente_config.html", _reload_context())

            provider_max_len = getattr(
                ClientePublerAccount._meta.get_field("provider"),
                "max_length",
                50,
            ) or 50
            if len(provider) > provider_max_len:
                messages.error(request, "Provider inválido (valor muito longo).")
                return render(request, "publer/cliente_config.html", _reload_context())

            if not raw_account_id:
                ClientePublerAccount.objects.filter(config=config, provider=provider).delete()
                messages.success(request, f"Vínculo removido para {provider}.")
                return render(request, "publer/cliente_config.html", _reload_context())

            if not raw_account_id.isdigit():
                messages.error(request, "Conta inválida.")
                return render(request, "publer/cliente_config.html", _reload_context())

            account_id = int(raw_account_id)

            account = PublerAccount.objects.filter(
                pk=account_id,
                workspace=config.workspace,
            ).first()

            if not account:
                messages.error(request, "Conta não encontrada (sincronize contas e confirme o workspace).")
                return render(request, "publer/cliente_config.html", _reload_context())

            account_provider = _norm_provider(getattr(account, "provider", ""))
            if account_provider and account_provider != provider:
                messages.error(request, "Conta inválida para o provider informado.")
                return render(request, "publer/cliente_config.html", _reload_context())

            ClientePublerAccount.objects.update_or_create(
                config=config,
                provider=provider,
                defaults={"account": account, "is_default": True},
            )
            messages.success(request, f"Vinculado {provider} -> {account.name or account.publer_id}.")
            return render(request, "publer/cliente_config.html", _reload_context())

        messages.error(request, "Ação inválida (action não reconhecida).")
        return render(request, "publer/cliente_config.html", _reload_context())

    return render(request, "publer/cliente_config.html", _reload_context())


@login_required
@require_POST
def publer_send_carousel(request, carousel_id: int):
    carousel = get_object_or_404(Carousel, pk=carousel_id)
    data = _get_request_data(request)

    workspace_id, account_id, debug = _resolve_workspace_and_account_for_carousel(request, carousel, data)
    if not workspace_id or not account_id:
        return JsonResponse(
            {
                "ok": False,
                "error": (
                    "Não foi possível resolver workspace/account do Publer. "
                    "Finalize o vínculo do cliente em /clientes/<id>/publer/ "
                    "ou envie workspace_id/account_id no request."
                ),
                "debug": debug,
            },
            status=400,
        )

    provider = _norm_provider(data.get("provider") or debug.get("provider") or "instagram") or "instagram"
    requested_link_url = (data.get("link_url") or data.get("url") or "").strip()
    wordpress_link_url = _resolve_carousel_wordpress_link(carousel)
    link_url = requested_link_url or wordpress_link_url
    link_source = "request" if requested_link_url else ("wordpress" if wordpress_link_url else "none")

    # Agendamento opcional
    scheduled_at = (data.get("scheduled_at") or "").strip() or None
    scheduled_source = "request" if scheduled_at else "none"
    planning_schedule_reason = "skipped"

    # Sem scheduled_at explícito: usa planejamento futuro do carrossel.
    if not scheduled_at:
        auto_scheduled_at, planning_schedule_reason = _resolve_carousel_scheduled_at_from_planning(carousel)
        if auto_scheduled_at:
            scheduled_at = auto_scheduled_at
            scheduled_source = "planning"

    # ✅ Padrão: publicar imediatamente (sem draft)
    publish_in = str(data.get("publish_now") or "").strip().lower()
    publish_now_explicit_true = publish_in in ("1", "true", "yes", "sim")
    publish_now_explicit_false = publish_in in ("0", "false", "no", "nao", "não")

    if scheduled_at:
        publish_now = False
        state = (data.get("state") or "scheduled").strip().lower()
    else:
        if publish_now_explicit_true:
            publish_now = True
        elif publish_now_explicit_false:
            publish_now = False
        else:
            publish_now = True  # ✅ default IMEDIATO
        # state não manda quando publish_now=True, mas mantemos coerente
        state = (data.get("state") or ("scheduled" if publish_now else "draft")).strip().lower()

    # 1) Coleta URLs geradas (Placid)
    image_urls = _collect_carousel_image_urls(request, carousel)
    if not image_urls:
        raw = getattr(carousel, "raw_json", None)
        db_bucket = raw.get("_placid_images") if isinstance(raw, dict) else None
        return JsonResponse(
            {
                "ok": False,
                "error": "Nenhuma imagem do carrossel foi encontrada no banco. Gere as imagens no preview antes de enviar.",
                "debug": {
                    "carousel_id": carousel.id,
                    "db_bucket_type": type(db_bucket).__name__,
                    "db_bucket_len": len(db_bucket) if isinstance(db_bucket, list) else None,
                },
            },
            status=400,
        )

    # 2) Decide content_type
    raw_content_type = (data.get("content_type") or "").strip().lower()
    if raw_content_type:
        if raw_content_type in ("carrossel", "instagram_carousel", "ig_carousel", "carousel"):
            content_type = "photo"  # ✅ no Publer, IG carousel costuma ser "photo" com múltiplas mídias
        else:
            content_type = raw_content_type
    else:
        # ✅ default seguro: "photo" (uma ou várias imagens)
        content_type = "photo"

    # 3) Upload /media
    try:
        media_objs = publer_upload_many_media_from_urls(
            workspace_id=str(workspace_id),
            urls=image_urls,
            filename_prefix=f"carousel-{carousel.id}",
        )
    except Exception as e:
        return JsonResponse(
            {
                "ok": False,
                "error": f"Erro ao enviar mídia ao Publer (/media): {e}",
                "debug": {"workspace_id": workspace_id, "account_id": account_id, "provider": provider},
            },
            status=502,
        )

    media_ids = [str(m.get("id")) for m in (media_objs or []) if isinstance(m, dict) and m.get("id")]
    if not media_ids:
        return JsonResponse(
            {
                "ok": False,
                "error": "Upload no Publer não retornou media_ids (lista vazia).",
                "debug": {"workspace_id": workspace_id, "account_id": account_id, "provider": provider, "media_objs": media_objs},
            },
            status=502,
        )

    text = (data.get("text") or getattr(carousel, "legenda", "") or "").strip()

    # 4) Cria job de post (publica agora se publish_now=True)
    link_retry_without_url = False
    link_retry_reason = ""
    try:
        job_payload = publer_create_posts_job(
            workspace_id=str(workspace_id),
            provider=str(provider),
            content_type=str(content_type),
            account_id=str(account_id),
            text=text,
            media_ids=media_ids,
            link_url=link_url,
            state=state,
            scheduled_at=scheduled_at,
            publish_now=publish_now,
        )
    except Exception as e:
        # Compatibilidade defensiva: alguns workspaces/contas podem rejeitar o campo "url".
        if link_url:
            link_retry_reason = str(e)
            try:
                job_payload = publer_create_posts_job(
                    workspace_id=str(workspace_id),
                    provider=str(provider),
                    content_type=str(content_type),
                    account_id=str(account_id),
                    text=text,
                    media_ids=media_ids,
                    link_url=None,
                    state=state,
                    scheduled_at=scheduled_at,
                    publish_now=publish_now,
                )
                link_retry_without_url = True
            except Exception as retry_exc:
                return JsonResponse(
                    {
                        "ok": False,
                        "error": f"Erro ao criar post no Publer: {retry_exc}",
                        "debug": {
                            "workspace_id": workspace_id,
                            "account_id": account_id,
                            "provider": provider,
                            "state": state,
                            "publish_now": publish_now,
                            "scheduled_at": scheduled_at,
                            "content_type": content_type,
                            "link_url": link_url,
                            "link_source": link_source,
                            "link_retry_without_url": True,
                            "link_retry_reason": link_retry_reason,
                        },
                    },
                    status=502,
                )
        else:
            return JsonResponse(
                {
                    "ok": False,
                    "error": f"Erro ao criar post no Publer: {e}",
                    "debug": {
                        "workspace_id": workspace_id,
                        "account_id": account_id,
                        "provider": provider,
                        "state": state,
                        "publish_now": publish_now,
                        "scheduled_at": scheduled_at,
                        "content_type": content_type,
                    },
                },
                status=502,
            )

    job_id = _extract_job_id(job_payload)

    # Loga publicação/reenviar no carrossel (best-effort)
    try:
        CarouselAuditLog.objects.create(
            carousel=carousel,
            user=request.user if getattr(request, "user", None) and request.user.is_authenticated else None,
            action=getattr(CarouselAuditLog, "ACTION_PUBLISH", "publish"),
            where="Publer",
            field="job_id",
            old_value="",
            new_value=str(job_id or ""),
        )
    except Exception:
        pass

    # Session (best-effort)
    jobs_bucket = request.session.get("publer_jobs_by_carousel") or {}
    if not isinstance(jobs_bucket, dict):
        jobs_bucket = {}

    jobs_bucket[str(carousel.id)] = {
        "job_id": job_id,
        "workspace_id": str(workspace_id),
        "account_id": str(account_id),
        "provider": str(provider),
        "link_url": link_url,
        "raw": job_payload,
    }
    request.session["publer_jobs_by_carousel"] = jobs_bucket
    request.session.modified = True

    # Preenche planejamento automaticamente com timestamp de publicação,
    # apenas quando não é um envio agendado explícito.
    planning_autofilled = False
    planning_autofill_reason = "skipped"
    if not scheduled_at:
        try:
            planning_autofilled, planning_autofill_reason = _autofill_publish_planning_if_empty(request, carousel)
        except Exception as exc:
            planning_autofill_reason = f"error:{exc.__class__.__name__}"

    return JsonResponse(
        {
            "ok": True,
            "job_id": job_id,
            "job": job_payload,
            "status_url": (
                f"/carrossel/{carousel.id}/job-status/?job_id={job_id}&workspace_id={workspace_id}"
                if job_id
                else None
            ),
            "debug": {
                **(debug or {}),
                "provider": provider,
                "content_type": content_type,
                "state": state,
                "publish_now": publish_now,
                "scheduled_at": scheduled_at,
                "scheduled_source": scheduled_source,
                "planning_schedule_reason": planning_schedule_reason,
                "media_count": len(media_ids),
                "link_url": link_url,
                "link_source": link_source,
                "link_retry_without_url": link_retry_without_url,
                "link_retry_reason": link_retry_reason,
                "planning_autofilled": planning_autofilled,
                "planning_autofill_reason": planning_autofill_reason,
            },
        }
    )


@login_required
@require_GET
def publer_carousel_job_status(request, carousel_id: int):
    jobs_bucket = request.session.get("publer_jobs_by_carousel") or {}
    if not isinstance(jobs_bucket, dict):
        jobs_bucket = {}

    meta = jobs_bucket.get(str(carousel_id)) or {}

    job_id = (request.GET.get("job_id") or meta.get("job_id") or "").strip()
    workspace_id = (request.GET.get("workspace_id") or meta.get("workspace_id") or "").strip()

    if not job_id:
        return JsonResponse({"ok": False, "error": "Nenhum job_id encontrado para este carrossel."}, status=404)

    if not workspace_id:
        # tenta re-resolver
        carousel = get_object_or_404(Carousel, pk=carousel_id)
        data = _get_request_data(request)
        ws, _acc, _debug = _resolve_workspace_and_account_for_carousel(request, carousel, data)
        workspace_id = (ws or "").strip()

    if not workspace_id:
        return JsonResponse({"ok": False, "error": "workspace_id não encontrado para consultar o job_status."}, status=400)

    try:
        raw = publer_job_status(workspace_id=str(workspace_id), job_id=str(job_id))
        job_data = _unwrap_job_status(raw)
        raw_status = job_data.get("status")
        status = _normalize_status(raw_status)
        done = _status_done(status)
        failures = _extract_failures(job_data)
        failed = status in ("failed", "error") or failures is not None

    except Exception as e:
        return JsonResponse({"ok": False, "error": f"Falha ao consultar status do job: {e}"}, status=502)

    return JsonResponse(
        {
            "ok": True,
            "job_id": job_id,
            "workspace_id": workspace_id,
            "status": status,          # normalizado (complete -> completed)
            "raw_status": raw_status,  # original
            "done": done,
            "failed": failed,
            "failures": failures,
            "raw": raw,               # payload completo (p/ debug)
            "data": job_data,          # data “unwrapped”
        }
    )
