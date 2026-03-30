# views.py
import json
import mimetypes
import os
import requests
from datetime import datetime, time, timedelta
import unicodedata
from urllib.parse import urlparse
from publer.constants import PUBLER_SUPPORTED_CONTENT_TYPES
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import user_passes_test
from django.core.files.base import ContentFile
from django.db import models
from django.db.models import Max, Count
from django.db.models.functions import Coalesce, TruncDate
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.http import JsonResponse, HttpResponseForbidden
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from datetime import datetime, time
from django.utils import timezone
from django.shortcuts import render
from django.core.paginator import Paginator
from .models import CarouselAuditLog
from .helpers import _audit_log, _make_where  # se helpers.py estiver no mesmo app

from .forms import CarouselTypeForm, PlacidTemplateForm
from .models import (
    Carousel,
    CarouselPage,
    PlacidSlot,
    PlacidImageAsset,
    CarouselPageSlotSelection,
    CarouselType,
    PlacidTemplate,
    CarouselTypeTemplate,
    PlacidTemplateSlot,
    CarouselPageSlotText,
    CarouselPageSlotUpload,
)

from .helpers import (
    _seed_slot_texts_from_webhook,
    _get_template_uuid_for_page,
    _get_template_obj_for_page,
    _get_compatible_slots_for_template,
    _slot_is_text,
    _slot_is_image_static,
    _slot_is_image_custom,
    _apply_legacy_text_fallback,
    _apply_page_dynamic_layers,
    staff_required,
    _has_field,
    _set_if_has,
    _is_client,
    _can_access_carousel,
    _can_generate,
    _persist_page_from_request,
    _create_empty_carousel_for_user,
    _can_access_carousel,
    _add_carousel_page,
    _delete_carousel_page,
    _get_placid_images_for_carousel,
    _set_placid_images_for_carousel,
    _upsert_placid_image_for_carousel,
    _can_access_carousel,
    _add_carousel_page,
    _delete_carousel_page,
    _audit_log,
    _make_where,
    _get_clientes_ids_for_user,
    _get_cliente_id_for_carousel,
)
from planejamento.models import PlanningItem


def _paginate(request, items, per_page: int = 20):
    paginator = Paginator(items, per_page)
    page_number = request.GET.get("page") or 1
    page_obj = paginator.get_page(page_number)
    params = request.GET.copy()
    params.pop("page", None)
    return page_obj, params.urlencode()
import logging
import re
from typing import Any, Dict, List, Tuple, Union

logger = logging.getLogger(__name__)


def _download_image_as_content_file(
    image_url: str,
    *,
    timeout: tuple[int, int] = (5, 20),
    max_bytes: int = 12 * 1024 * 1024,
) -> tuple[str, ContentFile] | None:
    """
    Baixa uma imagem HTTP(S) e devolve (filename, ContentFile) para ImageField.
    Retorna None em falha (URL inválida, não imagem, timeout, etc.).
    """
    image_url = (image_url or "").strip()
    if not image_url:
        return None

    parsed = urlparse(image_url)
    if parsed.scheme not in {"http", "https"}:
        return None

    try:
        response = requests.get(
            image_url,
            stream=True,
            timeout=timeout,
            headers={"User-Agent": "Feedeliza/1.0 (+carrossel_prefill)"},
        )
        response.raise_for_status()
    except requests.RequestException:
        return None

    content_type = ((response.headers.get("Content-Type") or "").split(";")[0]).strip().lower()
    if content_type and not content_type.startswith("image/"):
        response.close()
        return None

    total = 0
    chunks: list[bytes] = []
    try:
        for chunk in response.iter_content(chunk_size=64 * 1024):
            if not chunk:
                continue
            total += len(chunk)
            if total > max_bytes:
                return None
            chunks.append(chunk)
    finally:
        response.close()

    if not chunks:
        return None

    ext = (mimetypes.guess_extension(content_type) or "").lower()
    if ext == ".jpe":
        ext = ".jpg"
    if ext not in {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".svg"}:
        ext = os.path.splitext(parsed.path)[1].lower()
    if ext not in {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".svg"}:
        ext = ".jpg"

    filename = f"wp-featured-{timezone.now().strftime('%Y%m%d%H%M%S%f')}{ext}"
    return filename, ContentFile(b"".join(chunks))


def _assign_capa_image_to_first_image_slot(
    *,
    carousel_obj: Carousel,
    capa_page: CarouselPage,
    filename: str,
    file_bytes: bytes,
) -> tuple[bool, str]:
    """
    Preenche automaticamente o primeiro slot de imagem da capa.
    - image_custom: grava em CarouselPageSlotUpload
    - image_static: cria asset e seleciona em CarouselPageSlotSelection
    """
    if not file_bytes:
        return False, "empty_image"

    template_obj = _get_template_obj_for_page(carousel_obj.tipo, capa_page) if carousel_obj.tipo else None
    slots = _get_compatible_slots_for_template(template_obj)
    if slots is None:
        slots = list(PlacidSlot.objects.filter(ativo=True).order_by("id"))

    first_image_slot = next(
        (s for s in slots if _slot_is_image_custom(s) or _slot_is_image_static(s)),
        None,
    )
    if not first_image_slot:
        return False, "no_image_slot"

    if _slot_is_image_custom(first_image_slot):
        CarouselPageSlotUpload.objects.update_or_create(
            page=capa_page,
            slot=first_image_slot,
            defaults={"image": ContentFile(file_bytes, name=filename)},
        )
        return True, "image_custom"

    if _slot_is_image_static(first_image_slot):
        asset = PlacidImageAsset.objects.create(
            cliente=carousel_obj.cliente,
            name=f"Auto capa #{carousel_obj.id}",
            slot=first_image_slot,
            image=ContentFile(file_bytes, name=filename),
            ativo=True,
        )
        CarouselPageSlotSelection.objects.update_or_create(
            page=capa_page,
            slot=first_image_slot,
            defaults={"asset": asset},
        )
        return True, "image_static"

    return False, "unsupported_slot_kind"


def _try_json_loads(s: str) -> Tuple[bool, Any]:
    try:
        return True, json.loads(s)
    except Exception:
        return False, None

from typing import Any, Dict, List, Tuple

def _normalize_carousel_payload(parsed: Any) -> Tuple[bool, Dict[str, Any], str]:
    """
    Normaliza o payload para o formato canônico:
    {"carousel": {"total_paginas": int, "paginas": [...], "legenda": str, "hashtags": [...]}}
    Aceita:
      - {"carousel": {...}} (canônico)
      - {...} com chaves "paginas/legenda/hashtags" (wrap)
      - {"output": {...}} (alguns fluxos)
      - formatos legados com "tipo" nas páginas (converte para "pagina")

    Regras:
      - Permite carrossel com 1 página, desde que seja CAPA.
      - Se a legenda vier dentro da página 0 (paginas[0].legenda), promove para carousel.legenda.
      - Garante que exista CAPA (pagina="Capa").
      - Recalcula total_paginas conforme o número real de páginas normalizadas.
    """

    # Se vier lista, pega o primeiro dict útil
    if isinstance(parsed, list):
        for item in parsed:
            if isinstance(item, dict) and ("carousel" in item or "paginas" in item or "output" in item):
                parsed = item
                break

    if not isinstance(parsed, dict):
        return False, {}, "JSON parseado não é um objeto."

    # Permite receber {"output": {...}} também
    if "output" in parsed and isinstance(parsed["output"], (dict, list)):
        parsed = parsed["output"]  # pode virar dict ou list; list será tratada acima na próxima execução

        # Se "output" virar list, reprocessa
        if isinstance(parsed, list):
            for item in parsed:
                if isinstance(item, dict) and ("carousel" in item or "paginas" in item):
                    parsed = item
                    break

    if not isinstance(parsed, dict):
        return False, {}, "JSON parseado não é um objeto (após unwrap de 'output')."

    # carousel pode vir embrulhado ou “direto”
    if "carousel" in parsed and isinstance(parsed["carousel"], dict):
        carousel = parsed["carousel"]
    elif isinstance(parsed.get("paginas"), list):
        carousel = parsed
    else:
        return False, {}, "JSON final não contém 'carousel' nem 'paginas'."

    paginas = carousel.get("paginas")
    if not isinstance(paginas, list) or len(paginas) < 1:
        return False, {}, "JSON final inválido: 'paginas' ausente ou vazio."

    # -------------------------
    # Fallback: legenda veio na página 0
    # -------------------------
    if not (carousel.get("legenda") or "").strip():
        p0 = paginas[0] if paginas and isinstance(paginas[0], dict) else {}
        legenda_from_page = (p0.get("legenda") or "").strip()
        if legenda_from_page:
            carousel["legenda"] = legenda_from_page
            try:
                paginas[0].pop("legenda", None)
            except Exception:
                pass

    # -------------------------
    # Caso especial: 1 página sem "pagina", mas com titulo/subtitulo => é CAPA
    # -------------------------
    if len(paginas) == 1 and isinstance(paginas[0], dict):
        p0 = paginas[0]
        if p0.get("pagina") is None:
            titulo = (p0.get("titulo") or "").strip()
            subtitulo = (p0.get("subtitulo") or "").strip()
            if titulo or subtitulo:
                p0["pagina"] = "Capa"

    # -------------------------
    # Normalização das páginas
    # Aceita:
    # - {"pagina":"Capa","titulo","subtitulo"}
    # - {"pagina":2,"subtitulo","texto"}
    # - {"tipo":"capa"/"interna"/"final", ...}
    # -------------------------
    normalized_pages: List[Dict[str, Any]] = []
    internal_page_number = 2
    capa_found = False

    for p in paginas:
        if not isinstance(p, dict):
            continue

        # Formato canônico (já tem "pagina")
        if "pagina" in p:
            if p.get("pagina") == "Capa":
                capa_found = True
                normalized_pages.append(
                    {
                        "pagina": "Capa",
                        "titulo": (p.get("titulo") or "").strip(),
                        "subtitulo": (p.get("subtitulo") or "").strip(),
                    }
                )
            else:
                normalized_pages.append(
                    {
                        "pagina": p.get("pagina"),
                        "subtitulo": (p.get("subtitulo") or "").strip(),
                        "texto": (p.get("texto") or "").strip(),
                    }
                )
            continue

        # Formato por "tipo"
        tipo = (p.get("tipo") or "").strip().lower()

        if tipo == "capa":
            capa_found = True
            normalized_pages.append(
                {
                    "pagina": "Capa",
                    "titulo": (p.get("titulo") or "").strip(),
                    "subtitulo": (p.get("subtitulo") or "").strip(),
                }
            )
            continue

        if tipo in {"interna", "final"}:
            normalized_pages.append(
                {
                    "pagina": internal_page_number,
                    "subtitulo": (p.get("subtitulo") or "").strip(),
                    "texto": (p.get("texto") or "").strip(),
                }
            )
            internal_page_number += 1
            continue

        return False, {}, "Página inválida: sem 'pagina' e sem 'tipo'."

    if not capa_found:
        return False, {}, "JSON não contém a CAPA (pagina='Capa')."

    # Regras para 1 página: precisa ser CAPA
    if len(normalized_pages) == 1:
        if normalized_pages[0].get("pagina") != "Capa":
            return False, {}, "Carrossel de 1 página deve conter apenas a capa."

    hashtags = carousel.get("hashtags") or []
    if not isinstance(hashtags, list):
        return False, {}, "Campo 'hashtags' inválido (deve ser lista)."

    total_paginas = len(normalized_pages)

    normalized = {
        "carousel": {
            "total_paginas": total_paginas,
            "paginas": normalized_pages,
            "legenda": carousel.get("legenda") or "",
            "hashtags": hashtags,
        }
    }
    return True, normalized, ""


def _extract_probable_json(text: str) -> str:
    """
    Tenta extrair um JSON completo de dentro de um texto maior.
    Estratégia simples: do primeiro '{' ao último '}'.
    """
    if not isinstance(text, str):
        return text

    s = text.strip().lstrip("\ufeff")

    # Remove code fences comuns
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\s*", "", s)
        s = re.sub(r"\s*```$", "", s).strip()

    first = s.find("{")
    last = s.rfind("}")
    if first != -1 and last != -1 and last > first:
        return s[first:last + 1]
    return s



def _parse_n8n_output(data0: Dict[str, Any]) -> Tuple[bool, Dict[str, Any], str]:
    """
    Resolve o output do n8n em cenários reais:
      - output é string JSON (antigo)
      - output é dict (novo/structured)
      - output é string com lixo + JSON no meio (extrai)
    """
    output_raw = data0.get("output", None)
    if output_raw is None:
        return False, {}, "Resposta inesperada do n8n: faltou campo 'output'."

    # Caso A: já veio objeto
    if isinstance(output_raw, (dict, list)):
        ok, normalized, err = _normalize_carousel_payload(output_raw)
        return ok, normalized, err

    # Caso B: veio string
    if isinstance(output_raw, str):
        s = output_raw.strip()
        ok, parsed = _try_json_loads(s)
        if not ok:
            # tenta extrair JSON de dentro do texto
            s2 = _extract_probable_json(s)
            ok, parsed = _try_json_loads(s2)

        if not ok:
            # Aqui é o seu cenário: veio truncado/fragmentado; impossível recuperar com segurança.
            prefix = (s[:400] + ("..." if len(s) > 400 else ""))
            logger.error("Output n8n inválido/truncado. prefix=%r", prefix)
            return False, {}, "Campo 'output' não pôde ser convertido em JSON (provável truncamento/fragmento)."

        ok2, normalized, err = _normalize_carousel_payload(parsed)
        return ok2, normalized, err

    return False, {}, f"Campo 'output' veio em tipo inesperado: {type(output_raw).__name__}"

def _parse_n8n_output_payload(data: Any) -> Tuple[bool, Dict[str, Any], str]:
    """
    Aceita respostas n8n do tipo:
      A) [{"output": "<string JSON>"}]   (formato antigo)
      B) [{"output": {...objeto...}}]    (structured)
      C) {"output": ...}                 (alguns fluxos)
    Retorna sempre o objeto canônico: {"carousel": {...}}
    """
    data0 = None
    if isinstance(data, list) and data:
        data0 = data[0] if isinstance(data[0], dict) else None
    elif isinstance(data, dict):
        data0 = data
    if not data0:
        return False, {}, "Resposta inesperada do n8n (estrutura inválida)."

    if "output" not in data0:
        return False, {}, "Resposta inesperada do n8n (faltou campo 'output')."

    output_raw = data0.get("output")

    # 1) output já é dict/list (structured output ou pós-processamento)
    if isinstance(output_raw, (dict, list)):
        parsed = output_raw
    # 2) output é string (antigo)
    elif isinstance(output_raw, str):
        s = output_raw.strip()
        try:
            parsed = json.loads(s)
        except Exception:
            # tenta extrair JSON de dentro do texto
            s2 = _extract_probable_json(s)
            try:
                parsed = json.loads(s2)
            except Exception:
                prefix = (s[:400] + ("..." if len(s) > 400 else ""))
                logger.error("Output do n8n não é JSON válido (provável truncado/fragmentado). prefix=%r", prefix)
                return False, {}, "Campo 'output' não pôde ser convertido em JSON."
    else:
        return False, {}, f"Campo 'output' veio em tipo inesperado: {type(output_raw).__name__}"

    # Normaliza:
    # - se veio {"carousel": {...}} OK
    # - se veio {...} com "paginas" etc, embrulha como carousel
    if isinstance(parsed, dict) and "carousel" in parsed and isinstance(parsed["carousel"], dict):
        return True, parsed, ""
    if isinstance(parsed, dict) and "paginas" in parsed:
        return True, {"carousel": parsed}, ""
    if isinstance(parsed, list):
        # tenta achar dentro de lista um dict com carousel/paginas
        for item in parsed:
            if isinstance(item, dict) and "carousel" in item:
                return True, item, ""
            if isinstance(item, dict) and "paginas" in item:
                return True, {"carousel": item}, ""
        return False, {}, "JSON parseado não contém 'carousel' nem 'paginas'."

    return False, {}, "JSON parseado não contém 'carousel'."

# ==========================
# CONFIGS (fallback)
# ==========================
N8N_WEBHOOK_URL = (getattr(settings, "N8N_WEBHOOK_URL", "") or "").strip()
PLACID_API_KEY = (getattr(settings, "PLACID_API_KEY", "") or "").strip()

# ==========================
# CARROSSEL - INPUT
# ==========================
# carrossel/views.py

from django.apps import apps
from django.db.models import Q
from django.shortcuts import render, redirect
from django.contrib import messages

# ... mantenha seus imports existentes ...

def _get_cliente_model():
    """
    Busca o model Cliente sem acoplar import fixo.
    Espera app_label='clientes' e model='Cliente'.
    """
    try:
        return apps.get_model("clientes", "Cliente")
    except Exception:
        return None


def _get_clientes_visiveis_para_usuario(user):
    """
    Staff: todos os clientes.
    Não-staff: tenta resolver clientes vinculados ao usuário por padrões comuns.
    """
    Cliente = _get_cliente_model()
    if not Cliente:
        return None  # app clientes não disponível

    if user.is_authenticated and user.is_staff:
        return Cliente.objects.all().order_by("nome", "id")

    if not user.is_authenticated:
        return Cliente.objects.none()

    # 1) padrão: User tem FK cliente (user.cliente / user.cliente_id)
    cid = getattr(user, "cliente_id", None)
    if cid:
        return Cliente.objects.filter(id=cid).order_by("nome", "id")

    cliente_obj = getattr(user, "cliente", None)
    if cliente_obj is not None and getattr(cliente_obj, "id", None):
        return Cliente.objects.filter(id=cliente_obj.id).order_by("nome", "id")

    # 2) padrão: ManyToMany "clientes" no user
    if hasattr(user, "clientes"):
        try:
            return user.clientes.all().order_by("nome", "id")
        except Exception:
            pass

    # 2b) padrão atual: ClienteUser (memberships)
    try:
        return (
            Cliente.objects.filter(memberships__user=user, memberships__ativo=True, ativo=True)
            .distinct()
            .order_by("nome", "id")
        )
    except Exception:
        pass

    # 3) padrão: tabela intermediária (ex.: SiteUser) com FKs user/cliente
    # tenta alguns related_names comuns sem quebrar
    for lookup in (
        "site_users__user",
        "usuarios__user",
        "users__user",
        "siteuser__user",
        "siteuser_set__user",
    ):
        try:
            qs = Cliente.objects.filter(**{lookup: user}).distinct().order_by("nome", "id")
            if qs.exists():
                return qs
        except Exception:
            continue

    return Cliente.objects.none()


def _filter_tipos_por_cliente(tipos_qs, cliente_obj, user):
    """
    Filtra CarouselType pelo cliente selecionado quando o campo cliente existe
    e aponta para o model Cliente.

    - Se staff: permite também tipos globais (cliente NULL), se isso existir no seu banco.
    - Se não-staff: mostra apenas tipos do cliente selecionado.
    """
    if cliente_obj is None:
        return tipos_qs.none()

    try:
        field = CarouselType._meta.get_field("cliente")
    except Exception:
        # seu CarouselType não tem FK cliente -> não filtra
        return tipos_qs

    related_model = getattr(field, "related_model", None)
    ClienteModel = _get_cliente_model()

    # Só filtra se CarouselType.cliente realmente aponta para Cliente
    if ClienteModel and related_model == ClienteModel:
        if user.is_authenticated and user.is_staff:
            return tipos_qs.filter(Q(cliente=cliente_obj) | Q(cliente__isnull=True))
        return tipos_qs.filter(cliente=cliente_obj)

    # Se apontar para outro model (ex.: AUTH_USER_MODEL), não mexe aqui.
    return tipos_qs


def _user_can_edit_carousel(user, carousel) -> bool:
    if not user.is_authenticated:
        return False
    if user.is_staff:
        return True

    cliente_id = _get_cliente_id_for_carousel(carousel)
    if not cliente_id:
        return False

    try:
        ClienteUser = apps.get_model("clientes", "ClienteUser")
        if hasattr(ClienteUser, "user_can_edit_cliente"):
            return ClienteUser.user_can_edit_cliente(user, cliente_id)
        return ClienteUser.objects.filter(
            user=user,
            cliente_id=cliente_id,
            ativo=True,
            cliente__ativo=True,
            role__in=["owner", "editor"],
        ).exists()
    except Exception:
        return False


def _get_editable_cliente_ids_for_user(user) -> list[int]:
    if not user or not getattr(user, "is_authenticated", False):
        return []
    try:
        ClienteUser = apps.get_model("clientes", "ClienteUser")
        if hasattr(ClienteUser, "user_can_edit_cliente"):
            # quando existe helper, usamos o filtro direto
            qs = ClienteUser.objects.filter(
                user=user,
                ativo=True,
                cliente__ativo=True,
                role__in=["owner", "editor"],
            )
            return list(qs.values_list("cliente_id", flat=True))
        return list(
            ClienteUser.objects.filter(
                user=user,
                ativo=True,
                cliente__ativo=True,
                role__in=["owner", "editor"],
            ).values_list("cliente_id", flat=True)
        )
    except Exception:
        return []

def _extract_legenda_from_carousel_payload(carousel: object) -> str:
    """
    Resolve a legenda do payload do carrossel.
    Compatível com:
      - legenda no nível do carrossel: carousel["legenda"]
      - legenda dentro da primeira página (caso 1 página, como no seu JSON): carousel["paginas"][0]["legenda"]
    """
    if not isinstance(carousel, dict):
        return ""

    # 1) Preferência: legenda diretamente no carrossel
    legenda = carousel.get("legenda") or ""
    if isinstance(legenda, str) and legenda.strip():
        return legenda.strip()

    # 2) Fallback: legenda dentro da primeira página
    paginas = carousel.get("paginas") or []
    if isinstance(paginas, list) and paginas and isinstance(paginas[0], dict):
        legenda = paginas[0].get("legenda") or ""
        if isinstance(legenda, str) and legenda.strip():
            return legenda.strip()

    return ""


@login_required
def carrossel_home(request):
    """
    Dashboard com contagem de posts e carrosséis por cliente.
    """
    clientes_qs = _get_clientes_visiveis_para_usuario(request.user)
    if clientes_qs is None:
        messages.error(request, "App 'clientes' não está disponível ou model Cliente não foi encontrado.")
        return render(
            request,
            "carrossel/home.html",
            {"clientes": [], "clientes_data": [], "selected_cliente_id": None},
        )

    clientes = list(clientes_qs)
    allowed_ids = [c.id for c in clientes]

    raw_selected = (request.GET.get("cliente_id") or "").strip()
    selected_cliente_id = int(raw_selected) if raw_selected.isdigit() else None
    if selected_cliente_id and selected_cliente_id not in allowed_ids:
        selected_cliente_id = None

    if selected_cliente_id:
        request.session["active_cliente_id"] = selected_cliente_id

    target_ids = [selected_cliente_id] if selected_cliente_id else allowed_ids
    clientes_to_show = [c for c in clientes if (not selected_cliente_id or c.id == selected_cliente_id)]

    raw_period = (request.GET.get("period") or "").strip()
    allowed_periods = {7, 30, 90}
    session_period = request.session.get("dashboard_period_days")
    if raw_period.isdigit() and int(raw_period) in allowed_periods:
        period_days = int(raw_period)
        request.session["dashboard_period_days"] = period_days
    elif isinstance(session_period, int) and session_period in allowed_periods:
        period_days = session_period
    else:
        period_days = 7

    posts_counts: dict[int, dict] = {}
    posts_dates: dict[int, dict] = {}
    posts_series_by_cliente: dict[int, list] = {}
    carousels_series_by_cliente: dict[int, list] = {}
    now = timezone.now()
    since_dt = now - timedelta(days=period_days)
    prev_since_dt = now - timedelta(days=period_days * 2)
    start_day = timezone.localdate(now) - timedelta(days=period_days - 1)
    start_month = timezone.localdate(now).replace(day=1)
    prev_month_end = start_month - timedelta(days=1)
    start_prev_month = prev_month_end.replace(day=1)
    start_month_dt = timezone.make_aware(datetime.combine(start_month, time.min))
    start_prev_month_dt = timezone.make_aware(datetime.combine(start_prev_month, time.min))
    if target_ids:
        try:
            from wordpress.models import WPPost

            posts_rows = (
                WPPost.objects.filter(cliente_id__in=target_ids)
                .values("cliente_id")
                .annotate(
                    total=Count("id"),
                    draft=Count("id", filter=Q(status="draft")),
                    published=Count("id", filter=Q(status="publish")),
                    approval_pending=Count("id", filter=Q(approval_status="pending")),
                    approval_approved=Count("id", filter=Q(approval_status="approved")),
                    approval_rejected=Count("id", filter=Q(approval_status="rejected")),
                    approval_redo=Count("id", filter=Q(approval_status="redo")),
                    recent=Count("id", filter=Q(updated_at__gte=since_dt)),
                    recent_prev=Count("id", filter=Q(updated_at__gte=prev_since_dt, updated_at__lt=since_dt)),
                    month_current=Count("id", filter=Q(updated_at__gte=start_month_dt)),
                    month_prev=Count("id", filter=Q(updated_at__gte=start_prev_month_dt, updated_at__lt=start_month_dt)),
                )
            )
            posts_counts = {row["cliente_id"]: row for row in posts_rows}

            posts_date_rows = (
                WPPost.objects.filter(cliente_id__in=target_ids)
                .values("cliente_id")
                .annotate(
                    last_created=Max("created_at"),
                    last_updated=Max("updated_at"),
                    last_published=Max("last_published_at"),
                )
            )
            posts_dates = {row["cliente_id"]: row for row in posts_date_rows}

            posts_series_by_cliente = {cid: [0] * period_days for cid in target_ids}
            posts_series_rows = (
                WPPost.objects.filter(cliente_id__in=target_ids, updated_at__gte=since_dt)
                .annotate(day=TruncDate("updated_at"))
                .values("cliente_id", "day")
                .annotate(count=Count("id"))
            )
            for row in posts_series_rows:
                day = row.get("day")
                cid = row.get("cliente_id")
                if not day or cid not in posts_series_by_cliente:
                    continue
                idx = (day - start_day).days
                if 0 <= idx < period_days:
                    posts_series_by_cliente[cid][idx] = int(row.get("count") or 0)
        except Exception:
            posts_counts = {}
            posts_dates = {}
            posts_series_by_cliente = {}

    carousels_qs = Carousel.objects.annotate(
        resolved_cliente_id=Coalesce("cliente_id", "tipo__cliente_id")
    )
    if target_ids:
        carousels_qs = carousels_qs.filter(resolved_cliente_id__in=target_ids)
    else:
        carousels_qs = carousels_qs.filter(resolved_cliente_id__in=[])

    publish_action = getattr(CarouselAuditLog, "ACTION_PUBLISH", "publish")
    published_ids = (
        CarouselAuditLog.objects.filter(action=publish_action)
        .values_list("carousel_id", flat=True)
        .distinct()
    )

    carousels_total_rows = (
        carousels_qs.values("resolved_cliente_id")
        .annotate(total=Count("id", distinct=True))
    )
    carousels_published_rows = (
        carousels_qs.filter(id__in=published_ids)
        .values("resolved_cliente_id")
        .annotate(published=Count("id", distinct=True))
    )

    carousels_approval_rows = (
        carousels_qs.values("resolved_cliente_id")
        .annotate(
            approval_pending=Count("id", filter=Q(approval_status="pending")),
            approval_approved=Count("id", filter=Q(approval_status="approved")),
            approval_rejected=Count("id", filter=Q(approval_status="rejected")),
            approval_redo=Count("id", filter=Q(approval_status="redo")),
        )
    )

    carousels_approval_by = {row["resolved_cliente_id"]: row for row in carousels_approval_rows}

    carousels_total_by = {row["resolved_cliente_id"]: row["total"] for row in carousels_total_rows}
    carousels_published_by = {row["resolved_cliente_id"]: row["published"] for row in carousels_published_rows}
    carousels_recent_rows = (
        carousels_qs.values("resolved_cliente_id")
        .annotate(
            recent=Count("id", filter=Q(created_at__gte=since_dt)),
            recent_prev=Count("id", filter=Q(created_at__gte=prev_since_dt, created_at__lt=since_dt)),
            month_current=Count("id", filter=Q(created_at__gte=start_month_dt)),
            month_prev=Count("id", filter=Q(created_at__gte=start_prev_month_dt, created_at__lt=start_month_dt)),
        )
    )
    carousels_recent_by = {row["resolved_cliente_id"]: row["recent"] for row in carousels_recent_rows}
    carousels_recent_prev_by = {row["resolved_cliente_id"]: row["recent_prev"] for row in carousels_recent_rows}
    carousels_month_current_by = {row["resolved_cliente_id"]: row["month_current"] for row in carousels_recent_rows}
    carousels_month_prev_by = {row["resolved_cliente_id"]: row["month_prev"] for row in carousels_recent_rows}

    carousels_series_by_cliente = {cid: [0] * period_days for cid in target_ids} if target_ids else {}
    carousels_series_rows = (
        Carousel.objects.annotate(resolved_cliente_id=Coalesce("cliente_id", "tipo__cliente_id"))
        .filter(resolved_cliente_id__in=target_ids, created_at__gte=since_dt)
        .annotate(day=TruncDate("created_at"))
        .values("resolved_cliente_id", "day")
        .annotate(count=Count("id"))
    )
    for row in carousels_series_rows:
        day = row.get("day")
        cid = row.get("resolved_cliente_id")
        if not day or cid not in carousels_series_by_cliente:
            continue
        idx = (day - start_day).days
        if 0 <= idx < period_days:
            carousels_series_by_cliente[cid][idx] = int(row.get("count") or 0)

    carousels_dates_rows = (
        carousels_qs.values("resolved_cliente_id")
        .annotate(last_created=Max("created_at"))
    )
    carousels_dates = {row["resolved_cliente_id"]: row["last_created"] for row in carousels_dates_rows}

    published_dates_rows = (
        CarouselAuditLog.objects.filter(action=publish_action)
        .annotate(resolved_cliente_id=Coalesce("carousel__cliente_id", "carousel__tipo__cliente_id"))
        .filter(resolved_cliente_id__in=target_ids)
        .values("resolved_cliente_id")
        .annotate(last_published=Max("created_at"))
    )
    carousels_last_published = {
        row["resolved_cliente_id"]: row["last_published"] for row in published_dates_rows
    }

    clientes_data = []
    for cliente in clientes_to_show:
        post_row = posts_counts.get(cliente.id, {})
        posts_total = int(post_row.get("total") or 0)
        posts_draft = int(post_row.get("draft") or 0)
        posts_published = int(post_row.get("published") or 0)
        posts_recent = int(post_row.get("recent") or 0)
        posts_recent_prev = int(post_row.get("recent_prev") or 0)
        posts_month_current = int(post_row.get("month_current") or 0)
        posts_month_prev = int(post_row.get("month_prev") or 0)
        posts_other = max(posts_total - posts_draft - posts_published, 0)
        posts_approved = int(post_row.get("approval_approved") or 0)
        posts_rejected = int(post_row.get("approval_rejected") or 0)
        posts_redo = int(post_row.get("approval_redo") or 0)
        posts_pending = int(post_row.get("approval_pending") or 0)

        post_dates = posts_dates.get(cliente.id, {})
        posts_last_created = post_dates.get("last_created")
        posts_last_updated = post_dates.get("last_updated")
        posts_last_published = post_dates.get("last_published")

        car_total = int(carousels_total_by.get(cliente.id) or 0)
        car_published = int(carousels_published_by.get(cliente.id) or 0)
        car_draft = max(car_total - car_published, 0)
        car_recent = int(carousels_recent_by.get(cliente.id) or 0)
        car_recent_prev = int(carousels_recent_prev_by.get(cliente.id) or 0)
        car_month_current = int(carousels_month_current_by.get(cliente.id) or 0)
        car_month_prev = int(carousels_month_prev_by.get(cliente.id) or 0)
        car_last_created = carousels_dates.get(cliente.id)
        car_last_published = carousels_last_published.get(cliente.id)
        car_approval_row = carousels_approval_by.get(cliente.id, {})
        car_approved = int(car_approval_row.get("approval_approved") or 0)
        car_rejected = int(car_approval_row.get("approval_rejected") or 0)
        car_redo = int(car_approval_row.get("approval_redo") or 0)
        car_pending = int(car_approval_row.get("approval_pending") or 0)

        def _pct(part: int, total: int) -> int:
            return int(round((part / total) * 100)) if total else 0

        def _trend(current: int, previous: int) -> dict:
            delta = current - previous
            if previous == 0:
                if current == 0:
                    pct = 0
                    direction = "flat"
                else:
                    pct = 100
                    direction = "up"
            else:
                pct = int(round((delta / previous) * 100))
                direction = "up" if delta > 0 else "down" if delta < 0 else "flat"
            return {"delta": delta, "pct": pct, "dir": direction}

        posts_draft_pct = _pct(posts_draft, posts_total)
        posts_published_pct = _pct(posts_published, posts_total)
        posts_other_pct = max(0, 100 - posts_draft_pct - posts_published_pct) if posts_total else 0

        car_published_pct = _pct(car_published, car_total)
        car_draft_pct = max(0, 100 - car_published_pct) if car_total else 0

        clientes_data.append(
            {
                "cliente": cliente,
                "posts": {
                    "total": posts_total,
                    "draft": posts_draft,
                    "published": posts_published,
                    "other": posts_other,
                    "approved": posts_approved,
                    "rejected": posts_rejected,
                    "redo": posts_redo,
                    "pending": posts_pending,
                    "recent": posts_recent,
                    "recent_prev": posts_recent_prev,
                    "last_created": posts_last_created,
                    "last_updated": posts_last_updated,
                    "last_published": posts_last_published,
                    "draft_pct": posts_draft_pct,
                    "published_pct": posts_published_pct,
                    "other_pct": posts_other_pct,
                    "trend": _trend(posts_recent, posts_recent_prev),
                    "spark": posts_series_by_cliente.get(cliente.id, [0] * period_days),
                    "month_current": posts_month_current,
                    "month_prev": posts_month_prev,
                    "month_trend": _trend(posts_month_current, posts_month_prev),
                },
                "carrossels": {
                    "total": car_total,
                    "draft": car_draft,
                    "published": car_published,
                    "approved": car_approved,
                    "rejected": car_rejected,
                    "redo": car_redo,
                    "pending": car_pending,
                    "recent": car_recent,
                    "recent_prev": car_recent_prev,
                    "last_created": car_last_created,
                    "last_published": car_last_published,
                    "draft_pct": car_draft_pct,
                    "published_pct": car_published_pct,
                    "trend": _trend(car_recent, car_recent_prev),
                    "spark": carousels_series_by_cliente.get(cliente.id, [0] * period_days),
                    "month_current": car_month_current,
                    "month_prev": car_month_prev,
                    "month_trend": _trend(car_month_current, car_month_prev),
                },
            }
        )

    summary = None
    if clientes_data:
        posts_total_sum = sum(item["posts"]["total"] for item in clientes_data)
        posts_draft_sum = sum(item["posts"]["draft"] for item in clientes_data)
        posts_published_sum = sum(item["posts"]["published"] for item in clientes_data)
        posts_approved_sum = sum(item["posts"]["approved"] for item in clientes_data)
        posts_rejected_sum = sum(item["posts"]["rejected"] for item in clientes_data)
        posts_redo_sum = sum(item["posts"]["redo"] for item in clientes_data)
        posts_pending_sum = sum(item["posts"]["pending"] for item in clientes_data)

        car_total_sum = sum(item["carrossels"]["total"] for item in clientes_data)
        car_draft_sum = sum(item["carrossels"]["draft"] for item in clientes_data)
        car_published_sum = sum(item["carrossels"]["published"] for item in clientes_data)
        car_approved_sum = sum(item["carrossels"]["approved"] for item in clientes_data)
        car_rejected_sum = sum(item["carrossels"]["rejected"] for item in clientes_data)
        car_redo_sum = sum(item["carrossels"]["redo"] for item in clientes_data)
        car_pending_sum = sum(item["carrossels"]["pending"] for item in clientes_data)

        posts_last_updated_vals = [item["posts"]["last_updated"] for item in clientes_data if item["posts"]["last_updated"]]
        posts_last_published_vals = [item["posts"]["last_published"] for item in clientes_data if item["posts"]["last_published"]]
        car_last_created_vals = [item["carrossels"]["last_created"] for item in clientes_data if item["carrossels"]["last_created"]]
        car_last_published_vals = [item["carrossels"]["last_published"] for item in clientes_data if item["carrossels"]["last_published"]]

        posts_recent_sum = sum(item["posts"]["recent"] for item in clientes_data)
        posts_recent_prev_sum = sum(item["posts"]["recent_prev"] for item in clientes_data)
        posts_month_sum = sum(item["posts"]["month_current"] for item in clientes_data)
        posts_month_prev_sum = sum(item["posts"]["month_prev"] for item in clientes_data)
        car_recent_sum = sum(item["carrossels"]["recent"] for item in clientes_data)
        car_recent_prev_sum = sum(item["carrossels"]["recent_prev"] for item in clientes_data)
        car_month_sum = sum(item["carrossels"]["month_current"] for item in clientes_data)
        car_month_prev_sum = sum(item["carrossels"]["month_prev"] for item in clientes_data)

        def _trend_summary(current: int, previous: int) -> dict:
            delta = current - previous
            if previous == 0:
                if current == 0:
                    pct = 0
                    direction = "flat"
                else:
                    pct = 100
                    direction = "up"
            else:
                pct = int(round((delta / previous) * 100))
                direction = "up" if delta > 0 else "down" if delta < 0 else "flat"
            return {"delta": delta, "pct": pct, "dir": direction}

        summary = {
            "posts_total": posts_total_sum,
            "posts_draft": posts_draft_sum,
            "posts_published": posts_published_sum,
            "posts_approved": posts_approved_sum,
            "posts_rejected": posts_rejected_sum,
            "posts_redo": posts_redo_sum,
            "posts_pending": posts_pending_sum,
            "posts_last_updated": max(posts_last_updated_vals) if posts_last_updated_vals else None,
            "posts_last_published": max(posts_last_published_vals) if posts_last_published_vals else None,
            "car_total": car_total_sum,
            "car_draft": car_draft_sum,
            "car_published": car_published_sum,
            "car_approved": car_approved_sum,
            "car_rejected": car_rejected_sum,
            "car_redo": car_redo_sum,
            "car_pending": car_pending_sum,
            "car_last_created": max(car_last_created_vals) if car_last_created_vals else None,
            "car_last_published": max(car_last_published_vals) if car_last_published_vals else None,
            "posts_recent": posts_recent_sum,
            "posts_recent_prev": posts_recent_prev_sum,
            "posts_trend": _trend_summary(posts_recent_sum, posts_recent_prev_sum),
            "posts_month": posts_month_sum,
            "posts_month_prev": posts_month_prev_sum,
            "posts_month_trend": _trend_summary(posts_month_sum, posts_month_prev_sum),
            "car_recent": car_recent_sum,
            "car_recent_prev": car_recent_prev_sum,
            "car_trend": _trend_summary(car_recent_sum, car_recent_prev_sum),
            "car_month": car_month_sum,
            "car_month_prev": car_month_prev_sum,
            "car_month_trend": _trend_summary(car_month_sum, car_month_prev_sum),
        }

    single_cliente = clientes_data[0] if len(clientes_data) == 1 else None

    publer_analytics = None
    publer_analytics_error = ""
    publer_sync_url = ""
    try:
        from publer.analytics import build_publer_analytics_summary

        force_sync = request.GET.get("sync_analytics") == "1" and request.user.is_staff
        if request.user.is_staff:
            params = request.GET.copy()
            params["sync_analytics"] = "1"
            publer_sync_url = f"?{params.urlencode()}"

        publer_analytics = build_publer_analytics_summary(
            clientes_to_show,
            period_days=period_days,
            date_from=start_day,
            date_to=timezone.localdate(now),
            auto_sync=request.user.is_staff,
            force_sync=force_sync,
        )
    except Exception as e:
        publer_analytics_error = str(e)

    return render(
        request,
        "carrossel/home.html",
        {
            "clientes": clientes,
            "clientes_data": clientes_data,
            "selected_cliente_id": selected_cliente_id,
            "single_cliente": single_cliente,
            "summary": summary,
            "now": now,
            "period_days": period_days,
            "start_day": start_day,
            "publer_analytics": publer_analytics,
            "publer_analytics_error": publer_analytics_error,
            "publer_sync_url": publer_sync_url,
        },
    )


def carrossel_input(request):
    """
    - Em cima: seleciona Cliente e depois o Tipo (modelo).
    - Staff vê todos os clientes; usuário normal vê apenas os vinculados.
    - Tipos listados são os vinculados ao cliente selecionado.
    - Robustez: aceita output do n8n como string JSON (antigo) ou objeto (structured),
      e tenta recuperar JSON quando vier embrulhado.
    """
    # 0) limpeza de prefill quando não veio do WordPress
    if request.method == "GET" and request.GET.get("from_wp") != "1":
        request.session.pop("carrossel_prefill_text", None)
        request.session.pop("carrossel_prefill_post_id", None)
        request.session.pop("carrossel_prefill_tipo_id", None)
        request.session.pop("carrossel_prefill_featured_image_url", None)

    # 1) clientes visíveis
    clientes_qs = _get_clientes_visiveis_para_usuario(request.user)
    if clientes_qs is None:
        messages.error(request, "App 'clientes' não está disponível ou model Cliente não foi encontrado.")
        return redirect("carrossel:lista")

    if request.user.is_authenticated and not request.user.is_staff and not clientes_qs.exists():
        messages.error(request, "Seu usuário não está vinculado a nenhum cliente.")
        return redirect("carrossel:lista")

    # 2) cliente selecionado (GET > POST > session)
    selected_cliente_id = (
        request.GET.get("cliente_id")
        or request.POST.get("cliente_id")
        or request.session.get("active_cliente_id")
    )

    cliente_obj = None
    if selected_cliente_id and str(selected_cliente_id).isdigit():
        cliente_obj = clientes_qs.filter(id=int(selected_cliente_id)).first()

    if cliente_obj is None:
        cliente_obj = clientes_qs.first()

    if cliente_obj is not None:
        request.session["active_cliente_id"] = cliente_obj.id

    # 3) tipos (modelos) filtrados pelo cliente
    tipos_base = CarouselType.objects.filter(ativo=True).order_by("nome", "id")
    tipos = _filter_tipos_por_cliente(tipos_base, cliente_obj, request.user)

    # 3.1) Se veio do WordPress, tenta carregar o post para exibir no topo
    wp_post = None
    wp_post_id = request.session.get("carrossel_prefill_post_id")
    if wp_post_id:
        try:
            from wordpress.models import WPPost
            wp_post = WPPost.objects.select_related("cliente").filter(pk=wp_post_id).first()
            if wp_post and not request.user.is_staff:
                if not clientes_qs.filter(id=wp_post.cliente_id).exists():
                    wp_post = None
        except Exception:
            wp_post = None

    selected_tipo_id = (
        request.GET.get("tipo_id")
        or request.POST.get("tipo_id")
        or request.session.get("carrossel_prefill_tipo_id")
        or ""
    )
    tipo_selecionado = None
    if selected_tipo_id and str(selected_tipo_id).isdigit():
        tipo_selecionado = tipos.filter(id=int(selected_tipo_id)).first()

    prefill_foto_url = (request.session.get("carrossel_prefill_featured_image_url") or "").strip()

    if request.method == "POST":
        texto = (request.POST.get("texto") or "").strip()
        foto_upload = request.FILES.get("foto")
        foto_prefill_url = prefill_foto_url

        if not texto:
            messages.error(request, "Cole um texto antes de enviar.")
            return redirect(f"{request.path}?cliente_id={cliente_obj.id if cliente_obj else ''}")

        if not tipo_selecionado:
            tipo_selecionado = tipos.first()

        if not tipo_selecionado:
            messages.error(request, "Nenhum tipo de carrossel disponível para este cliente.")
            return redirect(f"{request.path}?cliente_id={cliente_obj.id if cliente_obj else ''}")

        webhook_url = (tipo_selecionado.n8n_webhook_url or "").strip() or N8N_WEBHOOK_URL

        if not webhook_url:
            messages.error(request, "Webhook do n8n não configurado para este tipo nem no ambiente.")
            return redirect(f"{request.path}?cliente_id={cliente_obj.id if cliente_obj else ''}&tipo_id={tipo_selecionado.id}")

        try:
            # Sugestão: timeout em 2 estágios para reduzir travas
            response = requests.post(webhook_url, json={"texto": texto}, timeout=(10, 180))
            response.raise_for_status()
        except requests.RequestException as e:
            messages.error(request, f"Erro ao comunicar com o n8n: {e}")
            return redirect(f"{request.path}?cliente_id={cliente_obj.id if cliente_obj else ''}&tipo_id={tipo_selecionado.id}")

        try:
            data = response.json()
        except json.JSONDecodeError:
            # Se vier HTML/erro do n8n, isso ajuda muito a diagnosticar
            prefix = (response.text[:400] + ("..." if len(response.text) > 400 else ""))
            logger.error("Resposta do n8n não é JSON. status=%s prefix=%r", response.status_code, prefix)
            messages.error(request, "Resposta do n8n não é JSON.")
            return redirect(f"{request.path}?cliente_id={cliente_obj.id if cliente_obj else ''}&tipo_id={tipo_selecionado.id}")

        ok, parsed, err = _parse_n8n_output_payload(data)
        if not ok:
            messages.error(request, err)
            return redirect(f"{request.path}?cliente_id={cliente_obj.id if cliente_obj else ''}&tipo_id={tipo_selecionado.id}")

        carousel_json = parsed.get("carousel")
        if not carousel_json:
            messages.error(request, "JSON final não contém 'carousel'.")
            return redirect(f"{request.path}?cliente_id={cliente_obj.id if cliente_obj else ''}&tipo_id={tipo_selecionado.id}")

        total_paginas = carousel_json.get("total_paginas") or 0
        paginas = carousel_json.get("paginas", []) or []
        legenda = _extract_legenda_from_carousel_payload(carousel_json)
        hashtags = carousel_json.get("hashtags", []) or []

        # Validação mínima defensiva (não quebra; só falha com mensagem)
        if not isinstance(paginas, list) or len(paginas) < 1:
            messages.error(request, "JSON final inválido: 'paginas' ausente ou vazio.")
            return redirect(f"{request.path}?cliente_id={cliente_obj.id if cliente_obj else ''}&tipo_id={tipo_selecionado.id}")

        carousel_obj = Carousel.objects.create(
            user=request.user if request.user.is_authenticated else None,
            cliente=cliente_obj,  # ✅ ESSENCIAL
            original_text=texto,
            total_paginas=total_paginas or len(paginas),
            legenda=legenda,
            hashtags=hashtags,
            raw_json=carousel_json,
            tipo=tipo_selecionado,
        )

        capa_page = None
        first_created_page = None
        for idx, pagina in enumerate(paginas):
            if not isinstance(pagina, dict):
                continue

            pagina_label = pagina.get("pagina")

            if pagina_label == "Capa":
                page_obj = CarouselPage.objects.create(
                    carousel=carousel_obj,
                    index=idx,
                    pagina_label="Capa",
                    titulo=pagina.get("titulo", "") or "",
                    subtitulo=pagina.get("subtitulo", "") or "",
                    texto="",
                )
                capa_page = page_obj
            else:
                page_obj = CarouselPage.objects.create(
                    carousel=carousel_obj,
                    index=idx,
                    pagina_label=str(pagina_label),
                    titulo="",
                    subtitulo=pagina.get("subtitulo", "") or "",
                    texto=pagina.get("texto", "") or "",
                )

            if first_created_page is None:
                first_created_page = page_obj

            _seed_slot_texts_from_webhook(carousel_json, pagina, page_obj)

        # Fallback para payloads "single" que não marcam explicitamente a página como "Capa".
        if capa_page is None:
            capa_page = first_created_page

        # Foto da capa (prioridade: upload manual > imagem destacada do artigo WP)
        if capa_page:
            image_filename = ""
            image_bytes: bytes | None = None

            if foto_upload:
                image_filename = os.path.basename(getattr(foto_upload, "name", "") or "") or "capa-upload.jpg"
                image_bytes = foto_upload.read() or b""
            elif foto_prefill_url:
                downloaded = _download_image_as_content_file(foto_prefill_url)
                if downloaded:
                    filename, content = downloaded
                    image_filename = filename
                    image_bytes = content.read() or b""
                else:
                    messages.warning(
                        request,
                        "Não foi possível carregar automaticamente a imagem destacada do artigo.",
                    )

            if image_bytes:
                capa_page.foto.save(image_filename, ContentFile(image_bytes), save=True)

                ok_slot, reason_slot = _assign_capa_image_to_first_image_slot(
                    carousel_obj=carousel_obj,
                    capa_page=capa_page,
                    filename=image_filename,
                    file_bytes=image_bytes,
                )
                if not ok_slot and reason_slot == "no_image_slot":
                    messages.warning(
                        request,
                        "A imagem foi salva na capa, mas não há slot de imagem compatível para auto-preenchimento.",
                    )

        # Se veio do WordPress, cria o vínculo com o post (sem quebrar o fluxo)
        wp_post_id = request.session.pop("carrossel_prefill_post_id", None)
        if wp_post_id:
            try:
                from wordpress.models import WPPost, WPPostCarouselLink
                post_obj = WPPost.objects.filter(pk=wp_post_id).first()
                if post_obj and (cliente_obj is None or post_obj.cliente_id == cliente_obj.id):
                    WPPostCarouselLink.objects.get_or_create(
                        post=post_obj,
                        carousel=carousel_obj,
                        defaults={"is_primary": True},
                    )
            except Exception:
                pass

        request.session.pop("carrossel_prefill_text", None)
        request.session.pop("carrossel_prefill_tipo_id", None)
        request.session.pop("carrossel_prefill_featured_image_url", None)

        request.session["carrossel_id"] = carousel_obj.id
        _set_placid_images_for_carousel(request, carousel_obj.id, [])
        return redirect("carrossel:preview")

    # GET
    return render(
        request,
        "carrossel/input.html",
        {
            "clientes": clientes_qs,
            "cliente": cliente_obj,
            "selected_cliente_id": str(cliente_obj.id) if cliente_obj else "",
            "tipos": tipos,
            "selected_tipo_id": str(tipo_selecionado.id) if tipo_selecionado else (str(selected_tipo_id) if selected_tipo_id else ""),
            "texto": (request.GET.get("texto") or request.session.get("carrossel_prefill_text") or ""),
            "wp_post": wp_post,
            "prefill_foto_url": prefill_foto_url,
        },
    )


# ==========================
# CARROSSEL - PREVIEW
# ==========================
@login_required
def carrossel_preview(request, carrossel_id=None):
    """
    Preview do carrossel com compatibilidade total:
    - Resolve template por página (page.placid_template) e mantém fallback.
    - Prepara slots compatíveis por template (se houver vínculos), senão mostra todos (fallback).
    - Miniaturas: lê/grava em banco (Carousel.raw_json["_placid_images"]).
    - Injeta available_templates + uuids resolvidos por página.
    """
    # -----------------------------
    # Resolve carrossel_id (compat)
    # -----------------------------
    if carrossel_id is None:
        carrossel_id = request.session.get("carrossel_id")
        if not carrossel_id:
            messages.error(request, "Nenhum carrossel selecionado. Gere um novo primeiro.")
            return redirect("carrossel:input")
    else:
        request.session["carrossel_id"] = carrossel_id

    carousel_obj = get_object_or_404(
        Carousel.objects.prefetch_related("pages").select_related("tipo"),
        pk=carrossel_id,
    )

    # -----------------------------
    # Permissão
    # -----------------------------
    if not request.user.is_staff:
        if not _can_access_carousel(request.user, carousel_obj):
            return HttpResponseForbidden("Você não tem permissão para acessar este carrossel.")

    # -----------------------------
    # Miniaturas: bucket por carrossel (NUNCA legado)
    # -----------------------------
    existing_imgs = _get_placid_images_for_carousel(request, carousel_obj.id)
    if not isinstance(existing_imgs, list):
        existing_imgs = []
        _set_placid_images_for_carousel(request, carousel_obj.id, [])

    # -----------------------------
    # Pages
    # -----------------------------
    pages = list(carousel_obj.pages.order_by("index"))
    total_pages = carousel_obj.total_paginas or len(pages) or 1

    # -----------------------------
    # Templates disponíveis (dropdown) — somente vinculados ao tipo
    # -----------------------------
    available_templates = []
    if carousel_obj.tipo_id:
        rels = (
            CarouselTypeTemplate.objects.filter(
                tipo=carousel_obj.tipo,
                ativo=True,
                template__ativo=True,
            )
            .select_related("template")
            .order_by("role", "ordem", "id")
        )
        seen_tpl_ids = set()
        for rel in rels:
            tpl = rel.template
            if not tpl or tpl.id in seen_tpl_ids:
                continue
            seen_tpl_ids.add(tpl.id)
            available_templates.append(tpl)

        # Compatibilidade legado: se o tipo ainda não foi migrado para vínculos V2,
        # usa os UUIDs fallback do próprio tipo (capa/interno).
        if not available_templates:
            legacy_uuids = []
            for raw_uuid in (
                getattr(carousel_obj.tipo, "placid_template_capa", "") or "",
                getattr(carousel_obj.tipo, "placid_template_interno", "") or "",
            ):
                uuid = raw_uuid.strip()
                if uuid and uuid not in legacy_uuids:
                    legacy_uuids.append(uuid)

            if legacy_uuids:
                legacy_templates = {
                    t.uuid: t
                    for t in PlacidTemplate.objects.filter(
                        ativo=True,
                        uuid__in=legacy_uuids,
                    )
                }
                available_templates = [
                    legacy_templates[uuid]
                    for uuid in legacy_uuids
                    if uuid in legacy_templates
                ]

    # -----------------------------
    # Slots master + mapas de persistência
    # -----------------------------
    slots_master = list(
        PlacidSlot.objects.filter(ativo=True).prefetch_related("assets")
    )
    slots_master_by_id = {s.id: s for s in slots_master}

    selections = (
        CarouselPageSlotSelection.objects.filter(page__in=pages)
        .select_related("slot", "asset", "page")
    )
    selection_map = {(sel.page_id, sel.slot_id): sel.asset_id for sel in selections}

    texts = (
        CarouselPageSlotText.objects.filter(page__in=pages)
        .select_related("slot", "page")
    )
    text_map = {(t.page_id, t.slot_id): (t.value or "") for t in texts}

    uploads = (
        CarouselPageSlotUpload.objects.filter(page__in=pages)
        .select_related("slot", "page")
    )
    upload_map = {(u.page_id, u.slot_id): u for u in uploads}

    # -----------------------------
    # Montagem das páginas para o template
    # -----------------------------
    paginas_dict = []

    for page in pages:
        # 1) Resolve template "efetivo" da página (por página -> defaults/fallback)
        template_obj = _get_template_obj_for_page(carousel_obj.tipo, page) if carousel_obj.tipo else None
        resolved_uuid = (getattr(template_obj, "uuid", "") or "").strip()

        # 2) Template persistido na página (se houver)
        page_tpl_uuid = ""
        try:
            if getattr(page, "placid_template_id", None):
                page_tpl_uuid = (getattr(getattr(page, "placid_template", None), "uuid", "") or "").strip()
        except Exception:
            page_tpl_uuid = ""

        # 3) Slots compatíveis por template (se existir vínculo). Se None => fallback (mostrar tudo + legacy)
        compatible_slots = _get_compatible_slots_for_template(template_obj)
        show_legacy_fields = (compatible_slots is None)

        if compatible_slots is None:
            slots_to_render = slots_master
        else:
            # garante instâncias “master” (com prefetch assets) quando possível
            slots_to_render = []
            for s in compatible_slots:
                slots_to_render.append(slots_master_by_id.get(s.id, s))

        # 4) Serializa slots (assets/seleções/textos/uploads)
        slots_data = []
        for slot in slots_to_render:
            # assets apenas para image_static
            if _slot_is_image_static(slot) and not _slot_is_image_custom(slot):
                try:
                    assets_qs = slot.assets.all()
                except Exception:
                    assets_qs = PlacidImageAsset.objects.filter(slot=slot)

                try:
                    assets_qs = assets_qs.filter(ativo=True)
                    assets = list(assets_qs)
                except Exception:
                    assets = [a for a in list(assets_qs) if getattr(a, "ativo", True)]
            else:
                assets = []

            slots_data.append(
                {
                    "slot": slot,
                    "assets": assets,
                    "selected_asset_id": selection_map.get((page.id, slot.id)),
                    "selected_text": text_map.get((page.id, slot.id), ""),
                    "uploaded": upload_map.get((page.id, slot.id)),
                }
            )

        base = {
            "page_id": page.id,
            "index": page.index,
            "slots": slots_data,
            "show_legacy_fields": show_legacy_fields,

            # NOVOS (para dropdown e debug)
            "resolved_template_uuid": resolved_uuid,
            "page_template_uuid": page_tpl_uuid,
        }

        if page.is_capa():
            base.update(
                {
                    "pagina": "Capa",
                    "titulo": page.titulo,
                    "subtitulo": page.subtitulo,
                    "foto": page.foto,
                }
            )
        else:
            base.update(
                {
                    # Para UI: número humano (2,3,4...) em vez de index (0,1,2...)
                    "pagina": page.index + 1,
                    "subtitulo": page.subtitulo,
                    "texto": page.texto,
                }
            )

        paginas_dict.append(base)

    # -----------------------------
    # Compat com seu template: separa capa e internas
    # -----------------------------
    capa = None
    paginas_internas = []
    for p in paginas_dict:
        if p.get("pagina") == "Capa" and capa is None:
            capa = p
        else:
            paginas_internas.append(p)

    last_publish = CarouselAuditLog.objects.filter(
        carousel=carousel_obj,
        action=getattr(CarouselAuditLog, "ACTION_PUBLISH", "publish"),
    ).order_by("-created_at").first()

    planning = PlanningItem.get_for_target(carousel_obj)

    context = {
        "total_paginas": carousel_obj.total_paginas or total_pages,
        "capa": capa,
        "paginas": paginas_internas,
        "legenda": carousel_obj.legenda,
        "hashtags": carousel_obj.hashtags,
        "placid_images": existing_imgs,
        "carousel_obj": carousel_obj,
        "can_generate": bool(request.user.is_staff),
        "can_approve": _user_can_edit_carousel(request.user, carousel_obj),
        "available_templates": available_templates,
        "publer_last_publish": last_publish,
        "planning": planning,
    }
    return render(request, "carrossel/preview.html", context)

# ==========================
# GERAR TODAS IMAGENS
# ==========================
@staff_required
def carrossel_generate_images(request):
    """
    Gera imagens de TODAS as páginas do carrossel atual.
    - Se AJAX: retorna JSON {ok:true, placid_images:[...]}.
    - Se navegação normal: usa messages + redirect.
    - Atualiza SEMPRE o snapshot persistido no banco para o preview mostrar miniaturas.
    """
    def _is_ajax(req) -> bool:
        return req.headers.get("X-Requested-With") == "XMLHttpRequest"

    def _json_ok(payload=None, status=200):
        data = {"ok": True}
        if payload:
            data.update(payload)
        return JsonResponse(data, status=status)

    def _json_err(msg: str, status=400, extra=None):
        data = {"ok": False, "error": msg}
        if extra:
            data["debug"] = extra
        return JsonResponse(data, status=status)

    if request.method != "POST":
        if _is_ajax(request):
            return _json_err("Método inválido. Use POST.", status=405)
        return redirect("carrossel:preview")

    carrossel_id = (
        request.POST.get("carrossel_id")
        or request.GET.get("carrossel_id")
        or request.session.get("carrossel_id")
    )
    if not carrossel_id:
        if _is_ajax(request):
            return _json_err("Nenhum carrossel selecionado (session carrossel_id vazio).", status=400)
        messages.error(request, "Nenhum carrossel selecionado.")
        return redirect("carrossel:input")

    carousel_obj = get_object_or_404(
        Carousel.objects.prefetch_related("pages").select_related("tipo"),
        pk=carrossel_id,
    )

    if not carousel_obj.tipo:
        if _is_ajax(request):
            return _json_err("Este carrossel não possui tipo associado.", status=400)
        messages.error(request, "Este carrossel não possui tipo associado.")
        return redirect("carrossel:preview")

    paginas = list(carousel_obj.pages.order_by("index"))
    total_paginas = carousel_obj.total_paginas or len(paginas) or 1

    if not PLACID_API_KEY:
        if _is_ajax(request):
            return _json_err("PLACID_API_KEY não configurado no ambiente.", status=500)
        messages.error(request, "PLACID_API_KEY não configurado no ambiente.")
        return redirect("carrossel:preview")

    headers = {
        "Authorization": f"Bearer {PLACID_API_KEY}",
        "Content-Type": "application/json",
    }

    imagens_placid = []

    for idx, page in enumerate(paginas):
        # 1) template por página, se existir
        template_uuid = None
        try:
            if getattr(page, "placid_template_id", None):
                template_uuid = page.placid_template.uuid
        except Exception:
            template_uuid = None

        # 2) fallback: resolver pelo tipo + lógica atual
        if not template_uuid:
            template_uuid = _get_template_uuid_for_page(carousel_obj.tipo, page)

        if not template_uuid:
            imagens_placid.append(
                {
                    "indice": idx,
                    "pagina": getattr(page, "pagina_label", None) or str(page.index + 1),
                    "status": "error",
                    "erro": "Template UUID não configurado (page/template_uuid, defaults ou fallback).",
                    "image_url": None,
                    "id": None,
                    "polling_url": None,
                }
            )
            continue

        layers = {}
        _apply_page_dynamic_layers(request, page, layers)
        _apply_legacy_text_fallback(page, carousel_obj, layers)

        # capa com foto (se existir)
        if hasattr(page, "is_capa") and callable(page.is_capa) and page.is_capa() and getattr(page, "foto", None):
            foto_url = request.build_absolute_uri(page.foto.url)
            layers["foto"] = {"image": foto_url}

        # paginação (mantém sua lógica)
        slide_number = page.index + 1
        filename = f"prox_{slide_number}-{total_paginas}.png"
        relative_path = f"{settings.MEDIA_URL}placid_assets/{filename}"
        paginacao_url = request.build_absolute_uri(relative_path)
        layers["paginacao"] = {"image": paginacao_url}

        payload = {
            "template_uuid": template_uuid,
            "layers": layers,
            "create_now": True,
            "passthrough": {
                "pagina": getattr(page, "pagina_label", None) or str(page.index + 1),
                "indice": idx,
                "carousel_id": carousel_obj.id,
            },
        }

        try:
            resp = requests.post(
                "https://api.placid.app/api/rest/images",
                headers=headers,
                json=payload,
                timeout=60,
            )
            resp.raise_for_status()
            out = resp.json()
        except requests.RequestException as e:
            imagens_placid.append(
                {
                    "indice": idx,
                    "pagina": getattr(page, "pagina_label", None) or str(page.index + 1),
                    "status": "error",
                    "erro": str(e),
                    "image_url": None,
                    "id": None,
                    "polling_url": None,
                }
            )
            continue
        except Exception:
            imagens_placid.append(
                {
                    "indice": idx,
                    "pagina": getattr(page, "pagina_label", None) or str(page.index + 1),
                    "status": "error",
                    "erro": "Erro ao interpretar resposta do Placid.",
                    "image_url": None,
                    "id": None,
                    "polling_url": None,
                }
            )
            continue

        imagens_placid.append(
            {
                "indice": idx,
                "pagina": getattr(page, "pagina_label", None) or str(page.index + 1),
                "status": out.get("status") or "queued",
                "image_url": out.get("image_url"),
                "id": out.get("id"),
                "polling_url": out.get("polling_url"),
                "erro": None,
            }
        )

    # CRÍTICO: grava no bucket por carrossel (é isso que alimenta o preview)
    _set_placid_images_for_carousel(request, carousel_obj.id, imagens_placid)

    if _is_ajax(request):
        return _json_ok({"placid_images": imagens_placid})

    messages.success(request, "Solicitações enviadas ao Placid.")
    return redirect("carrossel:preview")


# ==========================
# GERAR UMA IMAGEM (salva dados + slots)
# ==========================
@staff_required
@require_POST
def carrossel_generate_single_image(request, *args, **kwargs):
    """
    Gera a imagem de UMA página do carrossel atual.

    HARDENING:
      - Aceita qualquer nome de kwarg que o urls.py use (indice/page_index/index/i).
      - Se AJAX (fetch), responde SEMPRE JSON.
      - Atualiza SEMPRE snapshot persistido no banco para o preview mostrar miniaturas.
      - Usa template por página se existir; senão POST.template_uuid; senão fallback do tipo.
    """
    def _is_ajax(req) -> bool:
        return req.headers.get("X-Requested-With") == "XMLHttpRequest"

    def _json_ok(payload=None, status=200):
        data = {"ok": True}
        if payload:
            data.update(payload)
        return JsonResponse(data, status=status)

    def _json_err(msg: str, status=400, extra=None):
        data = {"ok": False, "error": msg}
        if extra:
            data["debug"] = extra
        return JsonResponse(data, status=status)

    # -----------------------------
    # Resolver índice com máxima tolerância
    # -----------------------------
    resolved = None

    # 1) kwargs (qualquer nome)
    for key in ("indice", "page_index", "index", "i"):
        if key in kwargs and kwargs[key] is not None:
            resolved = kwargs[key]
            break

    # 2) args (se alguém passou positional)
    if resolved is None and args:
        resolved = args[0]

    # 3) POST (FormData do preview)
    if resolved is None:
        raw = (
            request.POST.get("indice")
            or request.POST.get("page_index")
            or request.POST.get("index")
        )
        if raw is not None and str(raw).strip() != "":
            resolved = raw

    # 4) default
    try:
        resolved = int(resolved) if resolved is not None else 0
    except Exception:
        resolved = 0

    # -----------------------------
    # Resolve página/carrossel priorizando page_id (evita depender da sessão em multi-aba)
    # -----------------------------
    page = None
    carousel_obj = None

    page_id_raw = (request.POST.get("page_id") or "").strip()
    if page_id_raw.isdigit():
        page = (
            CarouselPage.objects.select_related("carousel", "carousel__tipo", "placid_template")
            .filter(pk=int(page_id_raw))
            .first()
        )
        if page is not None:
            carousel_obj = page.carousel
            resolved = int(getattr(page, "index", 0) or 0)
            request.session["carrossel_id"] = carousel_obj.id
            request.session.modified = True

    if carousel_obj is None:
        carrossel_id = request.session.get("carrossel_id")
        if not carrossel_id:
            return _json_err("Nenhum carrossel selecionado (session carrossel_id vazio).", status=400) if _is_ajax(request) else redirect("carrossel:input")

        carousel_obj = get_object_or_404(
            Carousel.objects.prefetch_related("pages").select_related("tipo"),
            pk=carrossel_id,
        )

    paginas = list(carousel_obj.pages.order_by("index"))
    if not paginas:
        if _is_ajax(request):
            return _json_err("Carrossel sem páginas.", status=400)
        messages.error(request, "Carrossel sem páginas.")
        return redirect("carrossel:preview")

    if page is None:
        if resolved < 0 or resolved >= len(paginas):
            if _is_ajax(request):
                return _json_err("Índice de página inválido.", status=400, extra={"indice": resolved, "total": len(paginas)})
            messages.error(request, "Índice de página inválido.")
            return redirect("carrossel:preview")
        page = paginas[resolved]
    else:
        # Garante consistência caso a página tenha sido reordenada desde o render do formulário.
        page = next((p for p in paginas if p.id == page.id), page)
        resolved = int(getattr(page, "index", resolved) or 0)

    # -----------------------------
    # Persistir (slots/textos/uploads/seleções/template_uuid etc.)
    # -----------------------------
    try:
        _persist_page_from_request(request, page)
    except Exception as e:
        if _is_ajax(request):
            return _json_err("Falha ao persistir dados da página antes de gerar.", status=500, extra={"exc": str(e)})
        raise

    # -----------------------------
    # Resolver template_uuid (por página -> POST -> fallback tipo)
    # -----------------------------
    template_uuid = None

    # 1) template persistido na página
    try:
        if getattr(page, "placid_template_id", None):
            template_uuid = page.placid_template.uuid
    except Exception:
        template_uuid = None

    # 2) template_uuid vindo do FormData (preview)
    if not template_uuid:
        posted_tpl = (request.POST.get("template_uuid") or "").strip()
        if posted_tpl:
            template_uuid = posted_tpl

    # 3) fallback pelo tipo (sua lógica atual)
    if not template_uuid:
        try:
            template_uuid = _get_template_uuid_for_page(carousel_obj.tipo, page)
        except Exception:
            template_uuid = None

    if not template_uuid:
        if _is_ajax(request):
            return _json_err("Template UUID não configurado (página/tipo/fallback).", status=400)
        messages.error(request, "Template UUID não configurado (página/tipo/fallback).")
        return redirect("carrossel:preview")

    # -----------------------------
    # Montar layers e chamar Placid
    # -----------------------------
    try:
        if not PLACID_API_KEY:
            if _is_ajax(request):
                return _json_err("PLACID_API_KEY não configurado no ambiente.", status=500)
            messages.error(request, "PLACID_API_KEY não configurado no ambiente.")
            return redirect("carrossel:preview")

        headers = {
            "Authorization": f"Bearer {PLACID_API_KEY}",
            "Content-Type": "application/json",
        }

        layers = {}
        _apply_page_dynamic_layers(request, page, layers)
        _apply_legacy_text_fallback(page, carousel_obj, layers)

        # capa com foto (se existir)
        if hasattr(page, "is_capa") and callable(page.is_capa) and page.is_capa() and getattr(page, "foto", None):
            foto_url = request.build_absolute_uri(page.foto.url)
            layers["foto"] = {"image": foto_url}

        # paginação
        total_paginas = carousel_obj.total_paginas or len(paginas) or 1
        slide_number = page.index + 1
        filename = f"prox_{slide_number}-{total_paginas}.png"
        relative_path = f"{settings.MEDIA_URL}placid_assets/{filename}"
        paginacao_url = request.build_absolute_uri(relative_path)
        layers["paginacao"] = {"image": paginacao_url}

        payload = {
            "template_uuid": template_uuid,
            "layers": layers,
            "create_now": True,
            "passthrough": {
                "pagina": getattr(page, "pagina_label", None) or str(page.index + 1),
                "indice": resolved,
                "carousel_id": carousel_obj.id,
            },
        }

        resp = requests.post(
            "https://api.placid.app/api/rest/images",
            headers=headers,
            json=payload,
            timeout=60,
        )

        if not resp.ok:
            try:
                body = (resp.text or "")[:800]
            except Exception:
                body = ""
            if _is_ajax(request):
                return _json_err("Erro ao gerar imagem no Placid.", status=500, extra={"status": resp.status_code, "body": body})
            messages.error(request, "Erro ao gerar imagem no Placid.")
            return redirect("carrossel:preview")

        try:
            out = resp.json()
        except Exception:
            if _is_ajax(request):
                return _json_err("Resposta não-JSON do Placid.", status=500, extra={"status": resp.status_code})
            messages.error(request, "Resposta inválida do Placid.")
            return redirect("carrossel:preview")

        # -----------------------------
        # CRÍTICO: atualizar miniaturas no bucket por carrossel
        # -----------------------------
        imagens_placid = _get_placid_images_for_carousel(request, carousel_obj.id) or []

        item = {
            "indice": resolved,
            "pagina": getattr(page, "pagina_label", None) or str(page.index + 1),
            "status": out.get("status") or "queued",
            "image_url": out.get("image_url"),
            "id": out.get("id"),
            "polling_url": out.get("polling_url"),
            "erro": None,
        }

        replaced = False
        for i, it in enumerate(imagens_placid):
            try:
                if int(it.get("indice", -999)) == int(resolved):
                    imagens_placid[i] = item
                    replaced = True
                    break
            except Exception:
                continue
        if not replaced:
            imagens_placid.append(item)

        imagens_placid.sort(key=lambda x: int(x.get("indice", 0)))
        _set_placid_images_for_carousel(request, carousel_obj.id, imagens_placid)

        if _is_ajax(request):
            return _json_ok({"indice": resolved, "template_uuid": template_uuid, "placid": item})

        messages.success(request, "Solicitação enviada ao Placid.")
        return redirect("carrossel:preview")

    except Exception as e:
        if _is_ajax(request):
            return _json_err("Erro interno ao gerar imagem.", status=500, extra={"exc": str(e)})
        raise

# ==========================
# LISTA DE CARROSSEIS
# ==========================
@login_required
def carrossel_lista(request):
    tipos = CarouselType.objects.filter(ativo=True).order_by("nome")

    selected_tipo = (request.GET.get("tipo") or "").strip()
    selected_from = (request.GET.get("from") or "").strip()
    selected_to = (request.GET.get("to") or "").strip()
    status_raw = (request.GET.get("status") or "").strip().lower()
    approval_raw = (request.GET.get("approval") or "").strip().lower()
    status_map = {
        "draft": "draft",
        "rascunho": "draft",
        "rascunhos": "draft",
        "publish": "published",
        "published": "published",
        "publicado": "published",
        "publicados": "published",
    }
    selected_status = status_map.get(status_raw, "")
    approval_choices = {s for (s, _) in getattr(Carousel, "APPROVAL_CHOICES", [])}
    selected_approval = approval_raw if approval_raw in approval_choices else ""

    raw_cliente_id = (request.GET.get("cliente_id") or "").strip()
    selected_cliente_id = int(raw_cliente_id) if raw_cliente_id.isdigit() else None

    clientes_qs = _get_clientes_visiveis_para_usuario(request.user)
    clientes = list(clientes_qs) if clientes_qs is not None else []
    allowed_cliente_ids = {c.id for c in clientes}
    if selected_cliente_id and allowed_cliente_ids and selected_cliente_id not in allowed_cliente_ids:
        selected_cliente_id = None

    if _is_client(request.user):
        cliente_ids = _get_clientes_ids_for_user(request.user)
        tipos = tipos.filter(cliente_id__in=cliente_ids)

    carousels_qs = (
        Carousel.objects.select_related("tipo")
        .prefetch_related("pages")
        .order_by("-created_at")
    )

    if _is_client(request.user):
        cliente_ids = _get_clientes_ids_for_user(request.user)

        # Se existir Carousel.cliente, filtra direto por ela
        if _has_field(Carousel, "cliente"):
            carousels_qs = carousels_qs.filter(
                Q(cliente_id__in=cliente_ids) | Q(user=request.user)  # fallback legado
            )
        else:
            carousels_qs = carousels_qs.filter(
                Q(tipo__cliente_id__in=cliente_ids) | Q(user=request.user)
            )

    if selected_cliente_id:
        if _has_field(Carousel, "cliente"):
            carousels_qs = carousels_qs.filter(
                Q(cliente_id=selected_cliente_id)
                | Q(cliente_id__isnull=True, tipo__cliente_id=selected_cliente_id)
            )
        else:
            carousels_qs = carousels_qs.filter(tipo__cliente_id=selected_cliente_id)

    if selected_status:
        publish_action = getattr(CarouselAuditLog, "ACTION_PUBLISH", "publish")
        published_ids = (
            CarouselAuditLog.objects.filter(action=publish_action)
            .values_list("carousel_id", flat=True)
            .distinct()
        )
        if selected_status == "published":
            carousels_qs = carousels_qs.filter(id__in=published_ids)
        elif selected_status == "draft":
            carousels_qs = carousels_qs.exclude(id__in=published_ids)

    if selected_approval:
        carousels_qs = carousels_qs.filter(approval_status=selected_approval)

    if selected_tipo and selected_tipo.isdigit():
        carousels_qs = carousels_qs.filter(tipo_id=int(selected_tipo))

    if selected_from:
        try:
            dt_from = datetime.strptime(selected_from, "%Y-%m-%d")
            dt_from = timezone.make_aware(datetime.combine(dt_from.date(), time.min))
            carousels_qs = carousels_qs.filter(created_at__gte=dt_from)
        except Exception:
            pass

    if selected_to:
        try:
            dt_to = datetime.strptime(selected_to, "%Y-%m-%d")
            dt_to = timezone.make_aware(datetime.combine(dt_to.date(), time.max))
            carousels_qs = carousels_qs.filter(created_at__lte=dt_to)
        except Exception:
            pass

    carrosseis = []
    for c in carousels_qs:
        pages = sorted(list(c.pages.all()), key=lambda p: p.index)
        capa = next((p for p in pages if p.is_capa()), None) or (pages[0] if pages else None)

        titulo = "(sem páginas)"
        if capa:
            titulo = capa.titulo or capa.subtitulo or "(sem título)"

        # tenta mostrar cliente do carrossel; senão, cliente do tipo
        cliente_obj = None
        try:
            if _has_field(Carousel, "cliente"):
                cliente_obj = getattr(c, "cliente", None)
        except Exception:
            cliente_obj = None
        if cliente_obj is None:
            cliente_obj = getattr(getattr(c, "tipo", None), "cliente", None)

        carrosseis.append(
            {
                "obj": c,
                "titulo": titulo,
                "tipo": (c.tipo.nome if getattr(c, "tipo", None) else None),
                "cliente": cliente_obj,
                "num_paginas": len(pages),
                "created_at": c.created_at,
            }
        )

    page_obj, querystring = _paginate(request, carrosseis, per_page=20)

    context = {
        "carrosseis": page_obj,
        "page_obj": page_obj,
        "querystring": querystring,
        "tipos": tipos,
        "selected_tipo": selected_tipo,
        "selected_from": selected_from,
        "selected_to": selected_to,
        "clientes": clientes,
        "selected_cliente_id": str(selected_cliente_id) if selected_cliente_id else "",
        "selected_status": selected_status,
        "approval_choices": getattr(Carousel, "APPROVAL_CHOICES", []),
        "selected_approval": selected_approval,
        "can_approve": request.user.is_staff or bool(_get_editable_cliente_ids_for_user(request.user)),
    }
    return render(request, "carrossel/lista.html", context)


@login_required
@require_POST
def carrossel_set_approval(request, carrossel_id: int):
    carousel = get_object_or_404(Carousel.objects.select_related("tipo"), pk=carrossel_id)

    if not _user_can_edit_carousel(request.user, carousel):
        return HttpResponseForbidden("Sem permissão para aprovar este carrossel.")

    status = (request.POST.get("approval_status") or "").strip()
    comment = (request.POST.get("comment") or "").strip()
    old_status = getattr(carousel, "approval_status", "")
    old_comment = (getattr(carousel, "approval_comment", "") or "").strip()
    allowed = {s for (s, _) in getattr(Carousel, "APPROVAL_CHOICES", [])}
    if status not in allowed:
        messages.error(request, "Status de aprovação inválido.")
        return redirect("carrossel:preview_id", carrossel_id=carousel.id)

    if status == Carousel.APPROVAL_REDO and not comment:
        messages.error(request, "Comentário é obrigatório para o status 'refazer'.")
        return redirect("carrossel:preview_id", carrossel_id=carousel.id)

    if status in (Carousel.APPROVAL_APPROVED, Carousel.APPROVAL_PENDING):
        comment = ""

    carousel.approval_status = status
    new_comment = comment if status in (Carousel.APPROVAL_REJECTED, Carousel.APPROVAL_REDO) else ""
    carousel.approval_comment = new_comment
    carousel.approval_updated_at = timezone.now()
    carousel.approval_updated_by = request.user if request.user.is_authenticated else None
    carousel.save(
        update_fields=[
            "approval_status",
            "approval_comment",
            "approval_updated_at",
            "approval_updated_by",
        ]
    )

    try:
        if old_status != status:
            _audit_log(
                carousel=carousel,
                user=request.user,
                action=CarouselAuditLog.ACTION_UPDATE,
                where="Aprovação",
                field="approval_status",
                old_value=old_status,
                new_value=status,
                page=None,
            )
        if old_comment != new_comment:
            _audit_log(
                carousel=carousel,
                user=request.user,
                action=CarouselAuditLog.ACTION_UPDATE,
                where="Aprovação",
                field="approval_comment",
                old_value=old_comment,
                new_value=new_comment,
                page=None,
            )
    except Exception:
        pass

    messages.success(request, "Status de aprovação atualizado.")
    return redirect("carrossel:preview_id", carrossel_id=carousel.id)


@login_required
@require_POST
def carrossel_bulk_approval(request):
    action = (request.POST.get("approval_status") or "").strip()
    comment = (request.POST.get("comment") or "").strip()
    ids = [int(x) for x in request.POST.getlist("ids") if str(x).isdigit()]
    return_qs = (request.POST.get("return_qs") or "").strip()

    url = reverse("carrossel:lista")
    if return_qs:
        url = f"{url}?{return_qs}"

    if not ids:
        messages.warning(request, "Selecione ao menos um carrossel para aprovar/rejeitar/refazer.")
        return redirect(url)

    allowed = {s for (s, _) in getattr(Carousel, "APPROVAL_CHOICES", [])}
    if action not in allowed:
        messages.error(request, "Selecione um status de aprovação válido.")
        return redirect(url)

    if action == Carousel.APPROVAL_REDO and not comment:
        messages.error(request, "Comentário é obrigatório para o status 'refazer'.")
        return redirect(url)

    qs = Carousel.objects.filter(id__in=ids)
    if not request.user.is_staff:
        cliente_ids = _get_editable_cliente_ids_for_user(request.user)
        qs = qs.filter(
            Q(cliente_id__in=cliente_ids)
            | Q(tipo__cliente_id__in=cliente_ids)
            | Q(user=request.user)
        )

    items_before = list(qs.only("id", "approval_status", "approval_comment"))
    total = len(items_before)
    if total == 0:
        messages.warning(request, "Nenhum carrossel selecionado pôde ser atualizado (permissões ou filtros).")
        return redirect(url)

    now = timezone.now()
    if action in (Carousel.APPROVAL_APPROVED, Carousel.APPROVAL_PENDING):
        comment = ""
    new_comment = comment if action in (Carousel.APPROVAL_REJECTED, Carousel.APPROVAL_REDO) else ""

    qs.update(
        approval_status=action,
        approval_comment=new_comment,
        approval_updated_at=now,
        approval_updated_by_id=request.user.id if request.user.is_authenticated else None,
    )

    try:
        for carousel in items_before:
            old_status = (getattr(carousel, "approval_status", "") or "").strip()
            old_comment = (getattr(carousel, "approval_comment", "") or "").strip()
            if old_status != action:
                _audit_log(
                    carousel=carousel,
                    user=request.user,
                    action=CarouselAuditLog.ACTION_UPDATE,
                    where="Aprovação (lote)",
                    field="approval_status",
                    old_value=old_status,
                    new_value=action,
                    page=None,
                )
            if old_comment != new_comment:
                _audit_log(
                    carousel=carousel,
                    user=request.user,
                    action=CarouselAuditLog.ACTION_UPDATE,
                    where="Aprovação (lote)",
                    field="approval_comment",
                    old_value=old_comment,
                    new_value=new_comment,
                    page=None,
                )
    except Exception:
        pass

    messages.success(request, f"{total} carrossel(is) atualizados para '{action}'.")
    return redirect(url)


@login_required
@require_POST
def carrossel_bulk_delete(request):
    ids = [int(x) for x in request.POST.getlist("ids") if str(x).isdigit()]
    return_qs = (request.POST.get("return_qs") or "").strip()

    url = reverse("carrossel:lista")
    if return_qs:
        url = f"{url}?{return_qs}"

    if not ids:
        messages.warning(request, "Selecione ao menos um carrossel para excluir.")
        return redirect(url)

    qs = Carousel.objects.filter(id__in=ids)

    if not request.user.is_staff:
        cliente_ids = _get_clientes_ids_for_user(request.user)
        qs = qs.filter(
            Q(cliente_id__in=cliente_ids)
            | Q(tipo__cliente_id__in=cliente_ids)
            | Q(user=request.user)
        )

    total = qs.count()
    if total == 0:
        messages.warning(request, "Nenhum carrossel selecionado pôde ser excluído (permissões ou filtros).")
        return redirect(url)

    qs.delete()
    messages.success(request, f"{total} carrossel(is) excluído(s) com sucesso.")
    return redirect(url)

# ==========================
# CRUD TIPOS (STAFF)
# ==========================
@staff_required
def tipo_lista(request):
    status = (request.GET.get("status") or "").strip()
    cliente_id = (request.GET.get("cliente") or "").strip()
    qs = CarouselType.objects.all().order_by("-id")

    if status == "ativos":
        qs = qs.filter(ativo=True)
    elif status == "inativos":
        qs = qs.filter(ativo=False)

    clientes = _get_clientes_visiveis_para_usuario(request.user)
    cliente_obj = None
    if cliente_id.isdigit() and clientes is not None:
        cliente_obj = clientes.filter(id=int(cliente_id)).first()
    if cliente_obj:
        qs = _filter_tipos_por_cliente(qs, cliente_obj, request.user)

    page_obj, querystring = _paginate(request, qs, per_page=20)
    return render(
        request,
        "carrossel/tipos_lista.html",
        {
            "tipos": page_obj,
            "page_obj": page_obj,
            "querystring": querystring,
            "selected_status": status,
            "clientes": clientes or [],
            "selected_cliente": cliente_id,
        },
    )


def _extract_form_cliente_id(form, *, fallback: int | None = None) -> int | None:
    try:
        raw = form["cliente"].value() if "cliente" in form.fields else None
    except Exception:
        raw = None
    raw_str = str(raw).strip() if raw is not None else ""
    if raw_str.isdigit():
        return int(raw_str)
    return fallback


@staff_required
def tipo_criar(request):
    cliente_id = (request.GET.get("cliente_id") or "").strip()

    if request.method == "POST":
        form = CarouselTypeForm(request.POST, request=request)
        if form.is_valid():
            obj = form.save()
            messages.success(request, f"Tipo '{obj.nome}' criado com sucesso.")
            return redirect("carrossel:tipo_lista")
        messages.error(request, "Revise os campos e tente novamente.")
    else:
        initial = {"ativo": True}
        if cliente_id.isdigit():
            initial["cliente"] = int(cliente_id)
        form = CarouselTypeForm(initial=initial, request=request)

    return render(request, "carrossel/tipo_form.html", {
    "form": form,
    "is_edit": False,
    "obj": None,
    "publer_cliente_id": _extract_form_cliente_id(form),
    "publer_supported_types_json": json.dumps(PUBLER_SUPPORTED_CONTENT_TYPES),
    "publer_accounts_provider_json": json.dumps(getattr(form, "publer_accounts_provider_map", {})),
    "has_publer_accounts": bool(getattr(form, "has_publer_accounts", False)),
})



@staff_required
def tipo_editar(request, pk: int):
    obj = get_object_or_404(CarouselType, pk=pk)
    cliente_id = (request.GET.get("cliente_id") or "").strip()

    if request.method == "POST":
        form = CarouselTypeForm(request.POST, instance=obj, request=request)
        if form.is_valid():
            obj = form.save()
            messages.success(request, f"Tipo '{obj.nome}' atualizado com sucesso.")
            return redirect("carrossel:tipo_lista")
        messages.error(request, "Revise os campos e tente novamente.")
    else:
        # se vier cliente_id via GET, força initial no render (útil para troca no dropdown)
        if cliente_id.isdigit():
            form = CarouselTypeForm(instance=obj, initial={"cliente": int(cliente_id)}, request=request)
        else:
            form = CarouselTypeForm(instance=obj, request=request)

    return render(request, "carrossel/tipo_form.html", {
    "form": form,
    "is_edit": True,
    "obj": obj,
    "publer_cliente_id": _extract_form_cliente_id(form, fallback=getattr(obj, "cliente_id", None)),
    "publer_supported_types_json": json.dumps(PUBLER_SUPPORTED_CONTENT_TYPES),
    "publer_accounts_provider_json": json.dumps(getattr(form, "publer_accounts_provider_map", {})),
    "has_publer_accounts": bool(getattr(form, "has_publer_accounts", False)),
    })


@require_POST
@staff_required
def tipo_toggle_ativo(request, pk: int):
    obj = get_object_or_404(CarouselType, pk=pk)
    obj.ativo = not obj.ativo
    obj.save(update_fields=["ativo"])
    messages.success(request, f"Tipo '{obj.nome}' {'ativado' if obj.ativo else 'desativado'}.")
    return redirect("carrossel:tipo_lista")


@staff_required
def tipo_confirm_delete(request, pk: int):
    obj = get_object_or_404(CarouselType, pk=pk)
    em_uso = obj.carrosseis.exists()
    return render(
        request,
        "carrossel/tipo_confirm_delete.html",
        {"obj": obj, "em_uso": em_uso},
    )


@require_POST
@staff_required
def tipo_delete(request, pk: int):
    obj = get_object_or_404(CarouselType, pk=pk)

    if obj.carrosseis.exists():
        messages.error(request, f"Não é possível excluir '{obj.nome}' porque há carrosséis vinculados a este tipo.")
        return redirect("carrossel:tipo_lista")

    try:
        obj.delete()
        messages.success(request, f"Tipo '{obj.nome}' excluído com sucesso.")
    except Exception as e:
        messages.error(request, f"Não foi possível excluir '{obj.nome}': {e}")

    return redirect("carrossel:tipo_lista")


@require_POST
@staff_required
def tipo_duplicar(request, pk: int):
    obj = get_object_or_404(CarouselType, pk=pk)

    base_nome = f"{obj.nome} (cópia)"
    novo_nome = base_nome
    i = 2
    while CarouselType.objects.filter(nome=novo_nome).exists():
        novo_nome = f"{base_nome} {i}"
        i += 1

    novo = CarouselType.objects.create(
        nome=novo_nome,
        placid_template_capa=obj.placid_template_capa,
        placid_template_interno=obj.placid_template_interno,
        n8n_webhook_url=obj.n8n_webhook_url,
        ativo=False,
    )

    messages.success(request, f"Tipo duplicado: '{novo.nome}' (inativo).")
    return redirect("carrossel:tipo_editar", pk=novo.pk)


# ==========================
# V2 - CRUD PlacidTemplate (STAFF)
# ==========================
@staff_required
def placid_template_lista(request):
    status = (request.GET.get("status") or "").strip()
    qs = PlacidTemplate.objects.all().order_by("-id")
    if status == "ativos":
        qs = qs.filter(ativo=True)
    elif status == "inativos":
        qs = qs.filter(ativo=False)

    page_obj, querystring = _paginate(request, qs, per_page=20)
    return render(
        request,
        "carrossel/placid_template_lista.html",
        {"templates": page_obj, "page_obj": page_obj, "querystring": querystring, "selected_status": status},
    )


@staff_required
def placid_template_criar(request):
    if request.method == "POST":
        form = PlacidTemplateForm(request.POST)
        if form.is_valid():
            obj = form.save()
            messages.success(request, f"Template criado: {obj}.")
            return redirect("carrossel:placid_template_lista")
        messages.error(request, "Revise os campos e tente novamente.")
    else:
        form = PlacidTemplateForm(initial={"ativo": True})

    return render(
        request,
        "carrossel/placid_template_form.html",
        {"form": form, "is_edit": False, "obj": None},
    )


@staff_required
def placid_template_editar(request, pk: int):
    obj = get_object_or_404(PlacidTemplate, pk=pk)

    if request.method == "POST":
        form = PlacidTemplateForm(request.POST, instance=obj)
        if form.is_valid():
            obj = form.save()
            messages.success(request, f"Template atualizado: {obj}.")
            return redirect("carrossel:placid_template_lista")
        messages.error(request, "Revise os campos e tente novamente.")
    else:
        form = PlacidTemplateForm(instance=obj)

    return render(
        request,
        "carrossel/placid_template_form.html",
        {"form": form, "is_edit": True, "obj": obj},
    )


@require_POST
@staff_required
def placid_template_toggle_ativo(request, pk: int):
    obj = get_object_or_404(PlacidTemplate, pk=pk)
    obj.ativo = not obj.ativo
    obj.save(update_fields=["ativo"])
    messages.success(request, f"Template '{obj}' {'ativado' if obj.ativo else 'desativado'}.")
    return redirect("carrossel:placid_template_lista")


@staff_required
def placid_template_confirm_delete(request, pk: int):
    obj = get_object_or_404(PlacidTemplate, pk=pk)
    em_uso = obj.used_by_types.exists() or obj.template_slots.exists()

    return render(
        request,
        "carrossel/placid_template_confirm_delete.html",
        {
            "obj": obj,
            "em_uso": em_uso,
            "uso_tipos": obj.used_by_types.count(),
            "uso_slots": obj.template_slots.count(),
        },
    )


@require_POST
@staff_required
def placid_template_delete(request, pk: int):
    obj = get_object_or_404(PlacidTemplate, pk=pk)

    if obj.used_by_types.exists() or obj.template_slots.exists():
        messages.error(request, "Não é possível excluir: template está em uso (tipos e/ou slots).")
        return redirect("carrossel:placid_template_confirm_delete", pk=obj.pk)

    try:
        obj.delete()
        messages.success(request, "Template excluído com sucesso.")
    except Exception as e:
        messages.error(request, f"Não foi possível excluir: {e}")

    return redirect("carrossel:placid_template_lista")


# ==========================
# V2 - VINCULAR TEMPLATES AO TIPO (CarouselTypeTemplate)
# ==========================
@staff_required
def tipo_templates_v2(request, pk: int):
    tipo = get_object_or_404(CarouselType, pk=pk)

    roles = [
        (CarouselTypeTemplate.ROLE_CAPA, "Capa"),
        (CarouselTypeTemplate.ROLE_INTERNO, "Interno"),
    ]

    templates = PlacidTemplate.objects.filter(ativo=True).order_by("nome", "id")

    vinculos = (
        CarouselTypeTemplate.objects.filter(tipo=tipo)
        .select_related("template")
        .order_by("role", "ordem", "id")
    )

    if request.method == "POST":
        action = (request.POST.get("action") or "").strip()

        if action == "add":
            role = (request.POST.get("role") or "").strip()
            template_id = (request.POST.get("template_id") or "").strip()
            ordem_raw = (request.POST.get("ordem") or "").strip()
            ativo = request.POST.get("ativo") == "on"

            if role not in (CarouselTypeTemplate.ROLE_CAPA, CarouselTypeTemplate.ROLE_INTERNO):
                messages.error(request, "Selecione um role válido (capa/interno).")
                return redirect("carrossel:tipo_templates_v2", pk=tipo.pk)

            if not template_id.isdigit():
                messages.error(request, "Selecione um template válido.")
                return redirect("carrossel:tipo_templates_v2", pk=tipo.pk)

            template = get_object_or_404(PlacidTemplate, pk=int(template_id))

            if ordem_raw.isdigit():
                ordem = int(ordem_raw)
            else:
                max_ordem = (
                    CarouselTypeTemplate.objects.filter(tipo=tipo, role=role)
                    .aggregate(m=Max("ordem"))
                    .get("m")
                )
                ordem = (max_ordem or 0) + 1

            CarouselTypeTemplate.objects.create(
                tipo=tipo,
                template=template,
                role=role,
                ordem=ordem,
                ativo=ativo,
            )
            messages.success(request, "Vínculo criado.")
            return redirect("carrossel:tipo_templates_v2", pk=tipo.pk)

        if action == "toggle":
            rel_id = (request.POST.get("rel_id") or "").strip()
            if rel_id.isdigit():
                rel = get_object_or_404(CarouselTypeTemplate, pk=int(rel_id), tipo=tipo)
                rel.ativo = not rel.ativo
                rel.save(update_fields=["ativo"])
                messages.success(request, "Status atualizado.")
            return redirect("carrossel:tipo_templates_v2", pk=tipo.pk)

        if action == "delete":
            rel_id = (request.POST.get("rel_id") or "").strip()
            if rel_id.isdigit():
                rel = get_object_or_404(CarouselTypeTemplate, pk=int(rel_id), tipo=tipo)
                rel.delete()
                messages.success(request, "Vínculo removido.")
            return redirect("carrossel:tipo_templates_v2", pk=tipo.pk)

        messages.error(request, "Ação inválida.")
        return redirect("carrossel:tipo_templates_v2", pk=tipo.pk)

    return render(
        request,
        "carrossel/tipo_templates_v2.html",
        {"tipo": tipo, "roles": roles, "templates": templates, "vinculos": vinculos},
    )


# ==========================
# V2 - VINCULAR SLOTS AO TEMPLATE (PlacidTemplateSlot)
# ==========================
@staff_required
def placid_template_slots_v2(request, pk: int):
    template = get_object_or_404(PlacidTemplate, pk=pk)

    slots = PlacidSlot.objects.filter(ativo=True).order_by("label", "id")

    vinculos = (
        PlacidTemplateSlot.objects.filter(template=template)
        .select_related("slot")
        .order_by("ordem", "-required", "slot__label", "id")
    )

    if request.method == "POST":
        action = (request.POST.get("action") or "").strip()

        if action == "create":
            slot_id = (request.POST.get("slot_id") or "").strip()
            required = request.POST.get("required") == "on"
            ativo = request.POST.get("ativo") == "on"

            if not slot_id.isdigit():
                messages.error(request, "Selecione um slot válido.")
                return redirect("carrossel:placid_template_slots_v2", pk=template.pk)

            slot = get_object_or_404(PlacidSlot, pk=int(slot_id))

            PlacidTemplateSlot.objects.update_or_create(
                template=template,
                slot=slot,
                defaults={"required": required, "ativo": ativo},
            )

            messages.success(request, "Slot vinculado/atualizado para este template.")
            return redirect("carrossel:placid_template_slots_v2", pk=template.pk)

        if action == "toggle":
            rel_id = (request.POST.get("id") or "").strip()
            if not rel_id.isdigit():
                messages.error(request, "Vínculo inválido.")
                return redirect("carrossel:placid_template_slots_v2", pk=template.pk)

            rel = get_object_or_404(PlacidTemplateSlot, pk=int(rel_id), template=template)
            rel.ativo = not rel.ativo
            rel.save(update_fields=["ativo"])
            messages.success(request, "Status (ativo/inativo) atualizado.")
            return redirect("carrossel:placid_template_slots_v2", pk=template.pk)

        if action == "toggle_required":
            rel_id = (request.POST.get("id") or "").strip()
            if not rel_id.isdigit():
                messages.error(request, "Vínculo inválido.")
                return redirect("carrossel:placid_template_slots_v2", pk=template.pk)

            rel = get_object_or_404(PlacidTemplateSlot, pk=int(rel_id), template=template)
            rel.required = not rel.required
            rel.save(update_fields=["required"])
            messages.success(request, "Obrigatoriedade atualizada.")
            return redirect("carrossel:placid_template_slots_v2", pk=template.pk)

        if action == "delete":
            rel_id = (request.POST.get("id") or "").strip()
            if not rel_id.isdigit():
                messages.error(request, "Vínculo inválido.")
                return redirect("carrossel:placid_template_slots_v2", pk=template.pk)

            rel = get_object_or_404(PlacidTemplateSlot, pk=int(rel_id), template=template)
            rel.delete()
            messages.success(request, "Vínculo removido.")
            return redirect("carrossel:placid_template_slots_v2", pk=template.pk)

        if action == "reorder":
            # Espera: ids[]=<rel_id>&ids[]=<rel_id>... na ordem desejada
            ids = request.POST.getlist("ids[]") or request.POST.getlist("ids")
            ids = [x for x in ids if str(x).isdigit()]

            if not ids:
                messages.error(request, "Ordem inválida (nenhum id recebido).")
                return redirect("carrossel:placid_template_slots_v2", pk=template.pk)

            # Atualiza ordem sequencial: 1..N
            rels = {
                str(r.id): r
                for r in PlacidTemplateSlot.objects.filter(template=template, id__in=ids)
            }

            ordem = 1
            for rel_id in ids:
                rel = rels.get(str(rel_id))
                if not rel:
                    continue
                if rel.ordem != ordem:
                    rel.ordem = ordem
                    rel.save(update_fields=["ordem"])
                ordem += 1

            # Coloca no final os vínculos não enviados (caso existam)
            restantes = (
                PlacidTemplateSlot.objects.filter(template=template)
                .exclude(id__in=[int(x) for x in ids])
                .order_by("ordem", "id")
            )
            for rel in restantes:
                if rel.ordem != ordem:
                    rel.ordem = ordem
                    rel.save(update_fields=["ordem"])
                ordem += 1

            messages.success(request, "Ordem dos slots atualizada.")
            return redirect("carrossel:placid_template_slots_v2", pk=template.pk)


        messages.error(request, "Ação inválida.")
        return redirect("carrossel:placid_template_slots_v2", pk=template.pk)

    return render(
        request,
        "carrossel/placid_template_slots_v2.html",
        {"template": template, "slots": slots, "vinculos": vinculos},
    )


# ==========================
# V2 - CRUD PlacidSlot (staff)
# ==========================
@staff_required
def placid_slot_lista(request):
    status = (request.GET.get("status") or "").strip()
    q = (request.GET.get("q") or "").strip()

    qs = PlacidSlot.objects.all().order_by("code", "id")

    if status == "ativos":
        qs = qs.filter(ativo=True)
    elif status == "inativos":
        qs = qs.filter(ativo=False)

    if q:
        qs = qs.filter(models.Q(code__icontains=q) | models.Q(label__icontains=q))

    page_obj, querystring = _paginate(request, qs, per_page=20)
    return render(
        request,
        "carrossel/placid_slots_lista.html",
        {"slots": page_obj, "page_obj": page_obj, "querystring": querystring, "selected_status": status, "q": q},
    )


@staff_required
def placid_slot_criar(request):
    if request.method == "POST":
        code = (request.POST.get("code") or "").strip()
        label = (request.POST.get("label") or "").strip()

        template_tipo = (request.POST.get("template_tipo") or "").strip()

        slot_kind_post = (request.POST.get("_slot_kind") or "").strip().lower()  # text|image
        is_image_post = request.POST.get("is_image") == "on"
        is_image = (slot_kind_post == "image") or is_image_post

        text_kind = (request.POST.get("text_kind") or "").strip()
        text_max_length = (request.POST.get("text_max_length") or "").strip()

        # usado APENAS para decidir o kind (image_static vs image_custom)
        image_kind = (request.POST.get("image_kind") or "").strip().lower()  # "static"|"custom"|etc.
        image_note = (request.POST.get("image_note") or "").strip()

        ativo = request.POST.get("ativo") == "on"

        if not code or not label:
            messages.error(request, "Informe Code e Label.")
            return redirect("carrossel:placid_slot_criar")

        if PlacidSlot.objects.filter(code=code).exists():
            messages.error(request, "Já existe um slot com este Code.")
            return redirect("carrossel:placid_slot_criar")

        obj = PlacidSlot(
            code=code,
            label=label,
            ativo=ativo,
        )

        if template_tipo:
            _set_if_has(obj, "template_tipo", template_tipo)

        # kind: aqui está o ajuste para permitir image_custom mesmo sem campo image_kind no model
        if _has_field(PlacidSlot, "kind"):
            if is_image:
                obj.kind = "image_custom" if image_kind == "custom" else "image_static"
            else:
                obj.kind = "text"
        elif _has_field(PlacidSlot, "slot_kind"):
            obj.slot_kind = "image" if is_image else "text"
        else:
            try:
                obj.is_image = is_image
            except Exception:
                pass

        # CORREÇÃO DO ERRO: text_kind NÃO pode ir como None (DB NOT NULL).
        # Se o form não enviar, use o default do model ("title") ou um fallback seguro.
        if _has_field(PlacidSlot, "text_kind"):
            obj.text_kind = text_kind or getattr(PlacidSlot, "TEXT_TITLE", "title")

        if _has_field(PlacidSlot, "text_max_length"):
            obj.text_max_length = int(text_max_length) if text_max_length.isdigit() else None

        # Campos opcionais (se existirem no seu schema)
        if _has_field(PlacidSlot, "image_note"):
            obj.image_note = image_note or ""

        obj.save()

        messages.success(request, "Slot criado com sucesso.")
        return redirect("carrossel:placid_slot_lista")

    return render(
        request,
        "carrossel/placid_slot_form.html",
        {"is_edit": False, "obj": None},
    )


@staff_required
def placid_slot_editar(request, pk: int):
    obj = get_object_or_404(PlacidSlot, pk=pk)

    if request.method == "POST":
        code = (request.POST.get("code") or "").strip()
        label = (request.POST.get("label") or "").strip()

        template_tipo = (request.POST.get("template_tipo") or "").strip()

        slot_kind_post = (request.POST.get("_slot_kind") or "").strip().lower()
        is_image_post = request.POST.get("is_image") == "on"
        is_image = (slot_kind_post == "image") or is_image_post

        text_kind = (request.POST.get("text_kind") or "").strip()
        text_max_length = (request.POST.get("text_max_length") or "").strip()

        image_kind = (request.POST.get("image_kind") or "").strip().lower()
        image_note = (request.POST.get("image_note") or "").strip()

        ativo = request.POST.get("ativo") == "on"

        if not code or not label:
            messages.error(request, "Informe Code e Label.")
            return redirect("carrossel:placid_slot_editar", pk=obj.pk)

        if PlacidSlot.objects.exclude(pk=obj.pk).filter(code=code).exists():
            messages.error(request, "Já existe outro slot com este Code.")
            return redirect("carrossel:placid_slot_editar", pk=obj.pk)

        obj.code = code
        obj.label = label
        obj.ativo = ativo

        if template_tipo:
            _set_if_has(obj, "template_tipo", template_tipo)

        if _has_field(PlacidSlot, "kind"):
            if is_image:
                obj.kind = "image_custom" if image_kind == "custom" else "image_static"
            else:
                obj.kind = "text"
        elif _has_field(PlacidSlot, "slot_kind"):
            obj.slot_kind = "image" if is_image else "text"
        else:
            try:
                obj.is_image = is_image
            except Exception:
                pass

        # CORREÇÃO DO ERRO: nunca deixar text_kind como None
        if _has_field(PlacidSlot, "text_kind"):
            obj.text_kind = text_kind or getattr(PlacidSlot, "TEXT_TITLE", "title")

        if _has_field(PlacidSlot, "text_max_length"):
            obj.text_max_length = int(text_max_length) if text_max_length.isdigit() else None

        if _has_field(PlacidSlot, "image_note"):
            obj.image_note = image_note or ""

        obj.save()

        messages.success(request, "Slot atualizado com sucesso.")
        return redirect("carrossel:placid_slot_lista")

    return render(
        request,
        "carrossel/placid_slot_form.html",
        {"is_edit": True, "obj": obj},
    )


@require_POST
@staff_required
def placid_slot_toggle_ativo(request, pk: int):
    obj = get_object_or_404(PlacidSlot, pk=pk)
    obj.ativo = not obj.ativo
    obj.save(update_fields=["ativo"])
    messages.success(request, f"Slot '{obj.code}' {'ativado' if obj.ativo else 'desativado'}.")
    return redirect("carrossel:placid_slot_lista")


@staff_required
def placid_slot_confirm_delete(request, pk: int):
    obj = get_object_or_404(PlacidSlot, pk=pk)

    em_uso_assets = obj.assets.exists()
    em_uso_selections = obj.page_selections.exists()
    em_uso_templates = obj.in_templates.exists()
    em_uso_texts = getattr(obj, "page_texts", None).exists() if hasattr(obj, "page_texts") else False

    em_uso = em_uso_assets or em_uso_selections or em_uso_templates or em_uso_texts

    return render(
        request,
        "carrossel/placid_slot_confirm_delete.html",
        {
            "obj": obj,
            "em_uso": em_uso,
            "em_uso_assets": em_uso_assets,
            "em_uso_selections": em_uso_selections,
            "em_uso_templates": em_uso_templates,
            "em_uso_texts": em_uso_texts,
        },
    )


@require_POST
@staff_required
def placid_slot_delete(request, pk: int):
    obj = get_object_or_404(PlacidSlot, pk=pk)

    em_uso_assets = obj.assets.exists()
    em_uso_selections = obj.page_selections.exists()
    em_uso_templates = obj.in_templates.exists()
    em_uso_texts = getattr(obj, "page_texts", None).exists() if hasattr(obj, "page_texts") else False

    if em_uso_assets or em_uso_selections or em_uso_templates or em_uso_texts:
        messages.error(request, "Não é possível excluir este slot porque ele está em uso (assets, seleções, textos ou templates).")
        return redirect("carrossel:placid_slot_confirm_delete", pk=obj.pk)

    try:
        obj.delete()
        messages.success(request, "Slot excluído com sucesso.")
    except Exception as e:
        messages.error(request, f"Não foi possível excluir: {e}")

    return redirect("carrossel:placid_slot_lista")


# ==========================
# V2 - CRUD PlacidImageAsset (staff)
# ==========================
@staff_required
def placid_asset_lista(request):
    status = (request.GET.get("status") or "").strip()
    slot_id = (request.GET.get("slot") or "").strip()
    q = (request.GET.get("q") or "").strip()

    qs = (
        PlacidImageAsset.objects.select_related("slot")
        .all()
        .order_by("slot__code", "name", "id")
    )

    if status == "ativos":
        qs = qs.filter(ativo=True)
    elif status == "inativos":
        qs = qs.filter(ativo=False)

    if slot_id.isdigit():
        qs = qs.filter(slot_id=int(slot_id))

    if q:
        qs = qs.filter(
            models.Q(name__icontains=q)
            | models.Q(slot__code__icontains=q)
            | models.Q(slot__label__icontains=q)
        )

    slots = PlacidSlot.objects.all().order_by("code", "id")

    page_obj, querystring = _paginate(request, qs, per_page=20)
    return render(
        request,
        "carrossel/placid_assets_lista.html",
        {
            "assets": page_obj,
            "page_obj": page_obj,
            "querystring": querystring,
            "slots": slots,
            "selected_status": status,
            "selected_slot": slot_id,
            "q": q,
        },
    )


@staff_required
def placid_asset_criar(request):
    if request.method == "POST":
        slot_id = (request.POST.get("slot_id") or "").strip()
        name = (request.POST.get("name") or "").strip()
        ativo = request.POST.get("ativo") == "on"
        image = request.FILES.get("image")

        if not slot_id.isdigit():
            messages.error(request, "Selecione um slot válido.")
            return redirect("carrossel:placid_asset_criar")

        slot = get_object_or_404(PlacidSlot, pk=int(slot_id))

        if not name:
            messages.error(request, "Informe um nome para o asset.")
            return redirect("carrossel:placid_asset_criar")

        if getattr(slot, "is_image", False) and not image:
            messages.error(request, "Este slot é de imagem. Faça upload de um arquivo.")
            return redirect("carrossel:placid_asset_criar")

        PlacidImageAsset.objects.create(
            slot=slot,
            name=name,
            image=image,
            ativo=ativo,
        )
        messages.success(request, "Asset criado com sucesso.")
        return redirect("carrossel:placid_asset_lista")

    slots = PlacidSlot.objects.filter(ativo=True).order_by("code", "id")
    pre_slot = (request.GET.get("slot") or "").strip()

    return render(
        request,
        "carrossel/placid_asset_form.html",
        {"is_edit": False, "obj": None, "slots": slots, "pre_slot": pre_slot},
    )


@staff_required
def placid_asset_editar(request, pk: int):
    obj = get_object_or_404(PlacidImageAsset.objects.select_related("slot"), pk=pk)

    if request.method == "POST":
        slot_id = (request.POST.get("slot_id") or "").strip()
        name = (request.POST.get("name") or "").strip()
        ativo = request.POST.get("ativo") == "on"
        image = request.FILES.get("image")

        if not slot_id.isdigit():
            messages.error(request, "Selecione um slot válido.")
            return redirect("carrossel:placid_asset_editar", pk=obj.pk)

        slot = get_object_or_404(PlacidSlot, pk=int(slot_id))

        if not name:
            messages.error(request, "Informe um nome para o asset.")
            return redirect("carrossel:placid_asset_editar", pk=obj.pk)

        obj.slot = slot
        obj.name = name
        obj.ativo = ativo
        if image:
            obj.image = image
        obj.save()

        messages.success(request, "Asset atualizado com sucesso.")
        return redirect("carrossel:placid_asset_lista")

    slots = PlacidSlot.objects.filter(ativo=True).order_by("code", "id")
    return render(
        request,
        "carrossel/placid_asset_form.html",
        {"is_edit": True, "obj": obj, "slots": slots, "pre_slot": ""},
    )


@require_POST
@staff_required
def placid_asset_toggle_ativo(request, pk: int):
    obj = get_object_or_404(PlacidImageAsset, pk=pk)
    obj.ativo = not obj.ativo
    obj.save(update_fields=["ativo"])
    messages.success(request, f"Asset '{obj.name}' {'ativado' if obj.ativo else 'desativado'}.")
    return redirect("carrossel:placid_asset_lista")


@staff_required
def placid_asset_confirm_delete(request, pk: int):
    obj = get_object_or_404(PlacidImageAsset.objects.select_related("slot"), pk=pk)
    return render(request, "carrossel/placid_asset_confirm_delete.html", {"obj": obj})


@require_POST
@staff_required
def placid_asset_delete(request, pk: int):
    obj = get_object_or_404(PlacidImageAsset, pk=pk)
    obj.delete()
    messages.success(request, "Asset excluído com sucesso.")
    return redirect("carrossel:placid_asset_lista")

@require_POST
@login_required
@require_POST
def carrossel_save_page(request, indice=0, *args, **kwargs):
    """
    Endpoint de save do preview (FormData).

    Compatibilidade total com o legado:
    - Aceita parâmetro da URL (indice) mesmo que não use.
    - Resolve a página preferindo page_id, depois POST[indice], depois URL[indice].
    - Mantém o seu fluxo: chama _persist_page_from_request(request, page).
    """

    page = None
    carousel_obj = None

    # 1) Resolve por page_id globalmente (mais robusto para múltiplas abas)
    page_id_raw = (request.POST.get("page_id") or "").strip()
    if page_id_raw.isdigit():
        page = (
            CarouselPage.objects.select_related("carousel", "carousel__tipo")
            .filter(pk=int(page_id_raw))
            .first()
        )
        if page is not None:
            carousel_obj = page.carousel
            request.session["carrossel_id"] = carousel_obj.id
            request.session.modified = True

    # 2) Fallback legado pela sessão
    if carousel_obj is None:
        carrossel_id = request.session.get("carrossel_id")
        if not carrossel_id:
            return JsonResponse({"ok": False, "error": "Nenhum carrossel selecionado."}, status=400)
        carousel_obj = get_object_or_404(
            Carousel.objects.select_related("tipo").prefetch_related("pages"),
            pk=carrossel_id,
        )

    # Permissão (mantém seu padrão)
    if not request.user.is_staff:
        if not _can_access_carousel(request.user, carousel_obj):
            return JsonResponse({"ok": False, "error": "Sem permissão para editar este carrossel."}, status=403)

    # ----------------------------
    # 2) Se não achou por page_id, resolve por indice do POST
    # ----------------------------
    if page is None:
        indice_post = request.POST.get("indice", None)
        if indice_post is None:
            indice_post = request.POST.get("index", None)

        resolved_index = None
        if indice_post is not None:
            try:
                resolved_index = int(indice_post)
            except Exception:
                resolved_index = None

        # ----------------------------
        # 3) Se ainda não achou, usa indice da URL como fallback
        # ----------------------------
        if resolved_index is None:
            try:
                resolved_index = int(indice)
            except Exception:
                resolved_index = None

        if resolved_index is not None:
            page = carousel_obj.pages.filter(index=resolved_index).first()

    if page is None:
        return JsonResponse(
            {
                "ok": False,
                "error": "Página não encontrada. (Envie page_id ou indice válido).",
                "debug": {
                    "page_id": page_id_raw,
                    "post_indice": request.POST.get("indice") or request.POST.get("index"),
                    "url_indice": indice,
                    "carousel_id": getattr(carousel_obj, "id", None),
                },
            },
            status=404,
        )

    try:
        _persist_page_from_request(request, page)
    except Exception as e:
        return JsonResponse(
            {"ok": False, "error": f"Erro ao salvar página: {e}"},
            status=500,
        )

    # Qualquer alteração volta para pendente
    try:
        carousel_obj.approval_status = Carousel.APPROVAL_PENDING
        carousel_obj.approval_comment = ""
        carousel_obj.approval_updated_at = timezone.now()
        carousel_obj.approval_updated_by = request.user
        carousel_obj.save(
            update_fields=[
                "approval_status",
                "approval_comment",
                "approval_updated_at",
                "approval_updated_by",
            ]
        )
    except Exception:
        pass

    return JsonResponse({"ok": True})

@login_required
def carrossel_novo_vazio(request):
    """
    Fluxo do CLIENTE: cria um carrossel vazio (sem webhook) e manda para o preview.
    """
    tipos_qs = CarouselType.objects.filter(ativo=True).order_by("nome")

    # Cliente só enxerga tipos do(s) Cliente(s) dele
    if not request.user.is_staff:
        cliente_ids = _get_clientes_ids_for_user(request.user)
        tipos_qs = tipos_qs.filter(cliente_id__in=cliente_ids)

    tipo_id = (request.GET.get("tipo_id") or "").strip()

    tipo = None
    if tipo_id.isdigit():
        tipo = tipos_qs.filter(id=int(tipo_id)).first()
    if not tipo:
        tipo = tipos_qs.first()

    if not tipo:
        messages.error(request, "Nenhum tipo disponível para criar carrossel.")
        return redirect("carrossel:lista")

    # padrão: 5 páginas (1 capa + 4 internas)
    carousel = _create_empty_carousel_for_user(user=request.user, tipo=tipo, total_paginas=5)
    return redirect("carrossel:preview_id", carrossel_id=carousel.id)

from django.http import JsonResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_POST
from django.db import transaction

from .models import Carousel, CarouselPage, CarouselAuditLog
from .helpers import (
    _can_access_carousel,
    _add_carousel_page,
    _delete_carousel_page,
    _audit_log,
    _make_where,
)


@require_POST
def carrossel_add_page(request, carrossel_id: int):
    if not request.user.is_authenticated:
        return JsonResponse({"ok": False, "error": "not_authenticated"}, status=401)

    carousel = get_object_or_404(Carousel.objects.select_related("tipo"), pk=carrossel_id)

    if not _can_access_carousel(request.user, carousel):
        return HttpResponseForbidden("Sem permissão.")

    page = _add_carousel_page(carousel)

    _audit_log(
        carousel=carousel,
        user=request.user,
        action=CarouselAuditLog.ACTION_CREATE,
        where=_make_where(page=page, extra="Página adicionada"),
        field="page",
        old_value="",
        new_value=f"created page_id={page.id} index={page.index}",
        page=page,
    )

    try:
        carousel.approval_status = Carousel.APPROVAL_PENDING
        carousel.approval_comment = ""
        carousel.approval_updated_at = timezone.now()
        carousel.approval_updated_by = request.user
        carousel.save(
            update_fields=[
                "approval_status",
                "approval_comment",
                "approval_updated_at",
                "approval_updated_by",
            ]
        )
    except Exception:
        pass

    return JsonResponse({"ok": True, "page_id": page.id})


@require_POST
def carrossel_delete_page(request, carrossel_id: int, page_id: int):
    if not request.user.is_authenticated:
        return JsonResponse({"ok": False, "error": "not_authenticated"}, status=401)

    carousel = get_object_or_404(Carousel.objects.select_related("tipo"), pk=carrossel_id)

    if not _can_access_carousel(request.user, carousel):
        return HttpResponseForbidden("Sem permissão.")

    # snapshot mínimo antes
    page = carousel.pages.filter(pk=page_id).only("id", "index").first()

    deleted = _delete_carousel_page(carousel, page_id=page_id)
    if not deleted:
        return JsonResponse({"ok": False, "error": "cannot_delete"}, status=400)

    _audit_log(
        carousel=carousel,
        user=request.user,
        action=CarouselAuditLog.ACTION_DELETE,
        where=_make_where(page=page, extra="Página removida"),
        field="page",
        old_value=f"deleted page_id={page_id} index={getattr(page, 'index', '')}",
        new_value="",
        page=page,
    )

    try:
        carousel.approval_status = Carousel.APPROVAL_PENDING
        carousel.approval_comment = ""
        carousel.approval_updated_at = timezone.now()
        carousel.approval_updated_by = request.user
        carousel.save(
            update_fields=[
                "approval_status",
                "approval_comment",
                "approval_updated_at",
                "approval_updated_by",
            ]
        )
    except Exception:
        pass

    return JsonResponse({"ok": True})


@require_POST
def carrossel_reorder_pages(request, carrossel_id: int):
    if not request.user.is_authenticated:
        return JsonResponse({"ok": False, "error": "not_authenticated"}, status=401)

    carousel = get_object_or_404(Carousel.objects.select_related("tipo"), pk=carrossel_id)

    if not _can_access_carousel(request.user, carousel):
        return HttpResponseForbidden("Sem permissão.")

    ids = request.POST.getlist("ids[]") or request.POST.getlist("ids")
    ids = [x for x in ids if str(x).isdigit()]
    ids_int = [int(x) for x in ids]

    if not ids_int:
        return JsonResponse({"ok": False, "error": "no_ids"}, status=400)

    pages = list(carousel.pages.all().only("id", "index"))
    page_by_id = {p.id: p for p in pages}

    capa = next((p for p in pages if p.index == 0), None)
    internos = [p for p in pages if p.index != 0]
    internos_ids_set = {p.id for p in internos}

    if set(ids_int) != internos_ids_set:
        return JsonResponse({"ok": False, "error": "invalid_set"}, status=400)

    before_order = [(p.id, p.index) for p in sorted(internos, key=lambda x: x.index)]

    with transaction.atomic():
        if capa and capa.index != 0:
            capa.index = 0
            capa.save(update_fields=["index"])

        next_index = 1
        for pid in ids_int:
            p = page_by_id.get(pid)
            if not p:
                continue
            if p.index != next_index:
                p.index = next_index
                p.save(update_fields=["index"])
            next_index += 1

    # recarrega ordem final
    internos2 = list(carousel.pages.exclude(index=0).only("id", "index").order_by("index"))
    after_order = [(p.id, p.index) for p in internos2]

    _audit_log(
        carousel=carousel,
        user=request.user,
        action=CarouselAuditLog.ACTION_REORDER,
        where="Páginas internas / Reordenação",
        field="pages_order",
        old_value=str(before_order),
        new_value=str(after_order),
        page=None,
    )

    try:
        carousel.approval_status = Carousel.APPROVAL_PENDING
        carousel.approval_comment = ""
        carousel.approval_updated_at = timezone.now()
        carousel.approval_updated_by = request.user
        carousel.save(
            update_fields=[
                "approval_status",
                "approval_comment",
                "approval_updated_at",
                "approval_updated_by",
            ]
        )
    except Exception:
        pass

    return JsonResponse({"ok": True})

from django.contrib.auth.decorators import login_required
from django.shortcuts import render


@login_required
def carrossel_logs(request, carrossel_id: int):
    carousel = get_object_or_404(Carousel.objects.select_related("tipo"), pk=carrossel_id)

    if not _can_access_carousel(request.user, carousel):
        return HttpResponseForbidden("Sem permissão.")

    qs = (
        CarouselAuditLog.objects.filter(carousel=carousel)
        .select_related("user", "page", "slot")
        .order_by("-created_at", "-id")
    )

    paginator = Paginator(qs, 200)
    page_number = request.GET.get("page") or 1
    logs_page = paginator.get_page(page_number)

    return render(
        request,
        "carrossel/logs.html",
        {
            "carousel_obj": carousel,
            "logs_page": logs_page,
        },
    )
 
