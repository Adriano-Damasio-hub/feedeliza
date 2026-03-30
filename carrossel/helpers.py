# views.py
from __future__ import annotations
import json
import requests
from datetime import datetime, time
import unicodedata

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import user_passes_test
from django.db import models
from django.db.models import Max
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.db import transaction
from functools import wraps
from django.apps import apps
from django.contrib.auth.views import redirect_to_login
from django.http import HttpResponseForbidden, JsonResponse

from .forms import CarouselTypeForm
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
    CarouselAuditLog,  
)


# ==========================
# HELPERS DE MODEL (schema-safe)
# ==========================
def _safe_str(v) -> str:
    if v is None:
        return ""
    try:
        return str(v)
    except Exception:
        return ""


def _truncate_for_log(s: str, limit: int = 2000) -> str:
    s = _safe_str(s)
    if len(s) <= limit:
        return s
    return s[:limit] + "…(truncado)"


def _make_where(page: CarouselPage = None, slot: PlacidSlot = None, extra: str = "") -> str:
    parts = []
    if page is not None:
        try:
            parts.append(f"Página {page.index} ({_safe_str(getattr(page, 'pagina_label', ''))})".strip())
        except Exception:
            parts.append(f"Página {getattr(page, 'id', '')}")
    if slot is not None:
        parts.append(f"Slot {slot.code}")
    if extra:
        parts.append(extra)
    return " / ".join([p for p in parts if p])


def _audit_log(
    *,
    carousel: Carousel,
    user,
    action: str,
    where: str,
    field: str = "",
    old_value: str = "",
    new_value: str = "",
    page: CarouselPage = None,
    slot: PlacidSlot = None,
):
    # Evita logar quando não há carousel
    if not carousel:
        return

    # normaliza
    field = (field or "").strip()
    where = (where or "").strip()

    CarouselAuditLog.objects.create(
        carousel=carousel,
        page=page,
        slot=slot,
        user=user if getattr(user, "is_authenticated", False) else None,
        action=action or CarouselAuditLog.ACTION_UPDATE,
        where=where,
        field=field,
        old_value=_truncate_for_log(old_value),
        new_value=_truncate_for_log(new_value),
    )



def _has_field(model_cls, field_name: str) -> bool:
    try:
        return any(f.name == field_name for f in model_cls._meta.get_fields())
    except Exception:
        return hasattr(model_cls, field_name)


def _set_if_has(obj, field_name: str, value):
    if _has_field(obj.__class__, field_name):
        try:
            setattr(obj, field_name, value)
            return True
        except Exception:
            return False
    return False


# ==========================
# HELPERS DE PERMISSÃO
# ==========================
def _is_staff(user):
    return user.is_authenticated and user.is_staff


def staff_required(view_func):
    """
    - Se não estiver logado: manda para login.
    - Se estiver logado mas NÃO for staff: retorna 403 (sem redirecionar para login).
    """
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), settings.LOGIN_URL, "next")

        if not request.user.is_staff:
            # Se for AJAX/JSON, responde JSON 403.
            accept = (request.headers.get("Accept") or "").lower()
            is_ajax = request.headers.get("x-requested-with") == "XMLHttpRequest"
            if is_ajax or "application/json" in accept:
                return JsonResponse({"ok": False, "error": "staff_only"}, status=403)

            return HttpResponseForbidden("Apenas staff/admin pode acessar esta funcionalidade.")

        return view_func(request, *args, **kwargs)

    return _wrapped


# ==========================
# HELPERS DE PERMISSÃO (CLIENTE)
# ==========================
def _is_client(user):
    """
    Cliente = usuário autenticado que NÃO é staff.
    """
    return user.is_authenticated and not user.is_staff


def _get_clientes_ids_for_user(user) -> list[int]:
    """
    Retorna os IDs de clientes aos quais o usuário está vinculado (tabela clientes.ClienteUser).

    Se o app/model não existir (por qualquer motivo), retorna lista vazia.
    """
    if not user.is_authenticated:
        return []

    try:
        ClienteUser = apps.get_model("clientes", "ClienteUser")
    except Exception:
        return []

    qs = ClienteUser.objects.filter(user_id=user.id)

    # se existir campo "ativo", filtra
    try:
        if _has_field(ClienteUser, "ativo"):
            qs = qs.filter(ativo=True)
    except Exception:
        pass

    return list(qs.values_list("cliente_id", flat=True))


def _user_is_member_of_cliente(user, cliente_id: int) -> bool:
    if not user.is_authenticated or not cliente_id:
        return False
    return cliente_id in _get_clientes_ids_for_user(user)


def _get_cliente_id_for_carousel(carousel) -> int | None:
    """
    Prioridade:
      1) carousel.cliente_id (se existir)
      2) carousel.tipo.cliente_id (se existir)
      3) None
    """
    try:
        if _has_field(Carousel, "cliente") and getattr(carousel, "cliente_id", None):
            return int(carousel.cliente_id)
    except Exception:
        pass

    try:
        tipo = getattr(carousel, "tipo", None)
        if tipo is not None and _has_field(CarouselType, "cliente") and getattr(tipo, "cliente_id", None):
            return int(tipo.cliente_id)
    except Exception:
        pass

    return None


def _can_access_carousel(user, carousel) -> bool:
    """
    Staff acessa tudo.
    Cliente acessa se:
      - estiver vinculado ao cliente do carrossel (carousel.cliente) OU
      - estiver vinculado ao cliente do tipo (carousel.tipo.cliente) OU
      - fallback legado: se for o dono do carrossel (carousel.user)
    """
    if not user.is_authenticated:
        return False

    if user.is_staff:
        return True

    # 1) multi-tenant por Cliente
    cliente_id = _get_cliente_id_for_carousel(carousel)
    if cliente_id:
        return _user_is_member_of_cliente(user, cliente_id)

    # 2) fallback legado (se existir)
    try:
        if getattr(carousel, "user_id", None) == user.id:
            return True
    except Exception:
        pass

    return False


def _can_generate(user) -> bool:
    """
    Somente staff pode gerar imagens.
    """
    return user.is_authenticated and user.is_staff

# ==========================
# HELPERS - PERSISTÊNCIA DO PREVIEW (SALVAR SEM GERAR)
# ==========================



from django.db import transaction

def _persist_page_from_request(request, page: CarouselPage) -> None:
    """
    Persiste alterações vindas do preview para:
      - template_uuid da página (NOVO, persistente)
      - legenda do carrossel (se vier no POST)
      - campos legados da página (titulo/subtitulo/texto/foto)
      - slots (text / image_static / image_custom)
      - gera logs de auditoria quando possível

    Não depende de "indice": usa page recebido (já resolvido na view).
    Não gera imagem no Placid.
    """

    carousel: Carousel = page.carousel

    def _safe_audit(field: str, old: str, new: str, slot=None, extra: str = "") -> None:
        try:
            _audit_log(
                carousel=carousel,
                user=request.user,
                action=CarouselAuditLog.ACTION_UPDATE,
                where=_make_where(page=page, slot=slot, extra=extra),
                field=field,
                old_value=old or "",
                new_value=new or "",
                page=page,
                slot=slot,
            )
        except Exception:
            return

    with transaction.atomic():
        # ---------------------------------------------------------
        # (B0) TEMPLATE_UUID DA PÁGINA (NOVO, PERSISTENTE)
        # Espera POST "template_uuid" (string uuid do PlacidTemplate)
        # ---------------------------------------------------------
        if _has_field(CarouselPage, "placid_template"):
            tpl_uuid = request.POST.get("template_uuid")
            if tpl_uuid is not None:
                tpl_uuid = (tpl_uuid or "").strip()

                old_uuid = ""
                try:
                    old_tpl = getattr(page, "placid_template", None)
                    old_uuid = (getattr(old_tpl, "uuid", "") or "").strip()
                except Exception:
                    old_uuid = ""

                if not tpl_uuid:
                    # limpar seleção
                    if getattr(page, "placid_template_id", None):
                        page.placid_template = None
                        page.save(update_fields=["placid_template"])
                        _safe_audit(
                            field="page.placid_template",
                            old=old_uuid,
                            new="",
                            extra="Template removido (página)",
                        )
                else:
                    tpl = _try_parse_template_from_webhook_value(tpl_uuid)
                    if tpl:
                        new_uuid = (getattr(tpl, "uuid", "") or "").strip()
                        if new_uuid and new_uuid != old_uuid:
                            page.placid_template = tpl
                            page.save(update_fields=["placid_template"])
                            _safe_audit(
                                field="page.placid_template",
                                old=old_uuid,
                                new=new_uuid,
                                extra="Template alterado (página)",
                            )

        # ---------------------------------------------------------
        # (A) LEGENDA DO CARROSSEL (sem hashtags)
        # ---------------------------------------------------------
        legenda_form = request.POST.get("legenda")
        if legenda_form is not None:
            legenda_new = (legenda_form or "").strip()
            legenda_old = (getattr(carousel, "legenda", "") or "").strip()
            if legenda_new != legenda_old:
                carousel.legenda = legenda_new
                carousel.save(update_fields=["legenda"])
                _safe_audit(field="carousel.legenda", old=legenda_old, new=legenda_new, extra="Legenda do carrossel")

        # ---------------------------------------------------------
        # (B) CAMPOS LEGADOS DA PÁGINA
        # ---------------------------------------------------------
        titulo_form = request.POST.get("titulo")
        subtitulo_form = request.POST.get("subtitulo")
        texto_form = request.POST.get("texto")

        if page.is_capa():
            if titulo_form is not None:
                new = titulo_form
                old = page.titulo or ""
                if new != old:
                    page.titulo = new
                    _safe_audit(field="page.titulo", old=old, new=new, extra="Título (capa)")

            if subtitulo_form is not None:
                new = subtitulo_form
                old = page.subtitulo or ""
                if new != old:
                    page.subtitulo = new
                    _safe_audit(field="page.subtitulo", old=old, new=new, extra="Subtítulo (capa)")

            foto_file = request.FILES.get("foto")
            if foto_file:
                old = getattr(getattr(page, "foto", None), "name", "") or ""
                page.foto = foto_file
                new = getattr(getattr(page, "foto", None), "name", "") or "(upload)"
                _safe_audit(field="page.foto", old=old, new=new, extra="Foto (capa)")
        else:
            if subtitulo_form is not None:
                new = subtitulo_form
                old = page.subtitulo or ""
                if new != old:
                    page.subtitulo = new
                    _safe_audit(field="page.subtitulo", old=old, new=new, extra="Subtítulo (interna)")

            if texto_form is not None:
                new = texto_form
                old = page.texto or ""
                if new != old:
                    page.texto = new
                    _safe_audit(field="page.texto", old=old, new=new, extra="Texto (interna)")

        page.save()

        # ---------------------------------------------------------
        # (C) SLOTS (ativos)
        # ---------------------------------------------------------
        slots_qs = PlacidSlot.objects.filter(ativo=True).order_by("id")

        for slot in slots_qs:
            # image_custom: arquivo (slot_upload_<id>)
            if _slot_is_image_custom(slot):
                file_field = f"slot_upload_{slot.id}"
                upload_file = request.FILES.get(file_field)
                if not upload_file:
                    continue

                existing = CarouselPageSlotUpload.objects.filter(page=page, slot=slot).first()
                old_name = ""
                if existing and getattr(existing, "image", None):
                    old_name = existing.image.name or ""

                obj, _created = CarouselPageSlotUpload.objects.update_or_create(
                    page=page,
                    slot=slot,
                    defaults={"image": upload_file},
                )

                new_name = getattr(getattr(obj, "image", None), "name", "") or "(upload)"
                if new_name != old_name:
                    _safe_audit(field="slot.upload", old=old_name, new=new_name, slot=slot, extra=f"Upload ({slot.code})")
                continue

            # image_static: seleção asset (slot_<id>)
            if _slot_is_image_static(slot) and not _slot_is_image_custom(slot):
                field_name = f"slot_{slot.id}"
                asset_id_raw = (request.POST.get(field_name) or "").strip()

                if field_name not in request.POST:
                    continue

                if not asset_id_raw:
                    existing = CarouselPageSlotSelection.objects.filter(page=page, slot=slot).first()
                    if existing:
                        old = str(existing.asset_id or "")
                        existing.delete()
                        _safe_audit(field="slot.asset", old=old, new="", slot=slot, extra=f"Seleção removida ({slot.code})")
                    continue

                try:
                    asset_id = int(asset_id_raw)
                except Exception:
                    continue

                try:
                    asset = PlacidImageAsset.objects.get(pk=asset_id, slot=slot, ativo=True)
                except Exception:
                    continue

                existing = CarouselPageSlotSelection.objects.filter(page=page, slot=slot).first()
                old = str(existing.asset_id) if existing else ""
                if old != str(asset.id):
                    CarouselPageSlotSelection.objects.update_or_create(
                        page=page,
                        slot=slot,
                        defaults={"asset": asset},
                    )
                    _safe_audit(field="slot.asset", old=old, new=str(asset.id), slot=slot, extra=f"Seleção ({slot.code})")
                continue

            # text: slot_text_<id>
            field_name = f"slot_text_{slot.id}"
            if field_name not in request.POST:
                continue

            val_new = (request.POST.get(field_name) or "").strip()

            existing = CarouselPageSlotText.objects.filter(page=page, slot=slot).first()
            old = (existing.value or "").strip() if existing else ""

            if not val_new:
                if existing:
                    existing.delete()
                    _safe_audit(field="slot.text", old=old, new="", slot=slot, extra=f"Texto removido ({slot.code})")
            else:
                if val_new != old:
                    CarouselPageSlotText.objects.update_or_create(
                        page=page,
                        slot=slot,
                        defaults={"value": val_new},
                    )
                    _safe_audit(field="slot.text", old=old, new=val_new, slot=slot, extra=f"Texto ({slot.code})")
                    
# ==========================
# HELPERS - NORMALIZAÇÃO / MATCH "SLOT CODE" <-> "WEBHOOK FIELD"
# ==========================
def _norm_key(s: str) -> str:
    """
    Normaliza chaves para comparar:
      - trim
      - lower
      - remove acentos
      - colapsa espaços
    """
    if s is None:
        return ""
    s = str(s).strip().lower()
    s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    s = " ".join(s.split())
    return s


def _flatten_webhook_kv(carousel_json: dict, page_payload: dict) -> dict:
    """
    Constrói um dicionário (normalizado) de chave->valor (texto) vindo do webhook.
    """
    out = {}

    def _put(k, v):
        k2 = _norm_key(k)
        if not k2:
            return
        if v is None:
            return
        if isinstance(v, (dict, list)):
            return
        v2 = str(v).strip()
        if not v2:
            return
        out[k2] = v2

    if isinstance(page_payload, dict):
        for k, v in page_payload.items():
            if k == "slots":
                continue
            _put(k, v)

        if isinstance(page_payload.get("slots"), dict):
            for k, v in page_payload["slots"].items():
                _put(k, v)

    if isinstance(carousel_json, dict) and isinstance(carousel_json.get("slots"), dict):
        for k, v in carousel_json["slots"].items():
            _put(k, v)

    if isinstance(carousel_json, dict):
        _put("legenda", carousel_json.get("legenda", ""))

        hashtags = carousel_json.get("hashtags", []) or []
        if isinstance(hashtags, list):
            if len(hashtags) > 0:
                _put("hashtag1", hashtags[0])
            if len(hashtags) > 1:
                _put("hashtag2", hashtags[1])

    return out


def _slot_is_text(slot: PlacidSlot) -> bool:
    if hasattr(slot, "is_text"):
        try:
            return bool(slot.is_text)
        except Exception:
            pass
    if hasattr(slot, "kind"):
        try:
            return str(slot.kind) == "text"
        except Exception:
            pass
    return not bool(getattr(slot, "is_image", False))


def _slot_is_image_static(slot: PlacidSlot) -> bool:
    if hasattr(slot, "is_static_image"):
        try:
            return bool(slot.is_static_image)
        except Exception:
            pass
    if hasattr(slot, "kind"):
        try:
            return str(slot.kind) == "image_static"
        except Exception:
            pass
    return bool(getattr(slot, "is_image", False))


def _slot_is_image_custom(slot: PlacidSlot) -> bool:
    if hasattr(slot, "is_custom_image"):
        try:
            return bool(slot.is_custom_image)
        except Exception:
            pass
    if hasattr(slot, "kind"):
        try:
            return str(slot.kind) == "image_custom"
        except Exception:
            pass
    return False


def _seed_slot_texts_from_webhook(carousel_json: dict, page_payload: dict, page_obj: CarouselPage):
    kv = _flatten_webhook_kv(carousel_json, page_payload)

    slots = PlacidSlot.objects.filter(ativo=True).only("id", "code", "kind")
    slots = [s for s in slots if _slot_is_text(s)]

    for slot in slots:
        code_norm = _norm_key(slot.code)
        if not code_norm:
            continue
        val = kv.get(code_norm)
        if not val:
            continue

        CarouselPageSlotText.objects.update_or_create(
            page=page_obj,
            slot=slot,
            defaults={"value": val},
        )


# ==========================
# HELPERS - TEMPLATES (NOVO + FALLBACK)
# ==========================
def _get_template_uuid_for_page(carousel_type: CarouselType, is_capa_or_page) -> str:
    tpl = _get_template_obj_for_page(carousel_type, is_capa_or_page)
    return (getattr(tpl, "uuid", "") or "").strip()


def _get_template_obj_for_page(carousel_type: CarouselType, is_capa_or_page):
    """
    COMPAT TOTAL:
    - Legado chama (carousel_type, is_capa: bool)
    - Novo chama (carousel_type, page_obj)

    Se receber bool: mantém comportamento antigo.
    Se receber page: usa o resolver novo com prioridade page.template_uuid.
    """
    if not carousel_type:
        return None

    # novo: veio uma página
    if not isinstance(is_capa_or_page, bool):
        page = is_capa_or_page
        try:
            total_pages = int(getattr(page.carousel, "total_paginas", 0) or 0)
        except Exception:
            total_pages = 0
        if total_pages <= 0:
            try:
                total_pages = int(page.carousel.pages.count())
            except Exception:
                total_pages = 1

        return _resolve_template_obj_for_page(carousel_type, page, total_pages)

    # legado: veio bool
    is_capa = is_capa_or_page

    role = CarouselTypeTemplate.ROLE_CAPA if is_capa else CarouselTypeTemplate.ROLE_INTERNO

    rel = (
        CarouselTypeTemplate.objects.filter(
            tipo=carousel_type,
            role=role,
            ativo=True,
            template__ativo=True,
        )
        .select_related("template")
        .order_by("ordem", "id")
        .first()
    )
    if rel and rel.template:
        return rel.template

    uuid = (carousel_type.placid_template_capa if is_capa else carousel_type.placid_template_interno) or ""
    uuid = uuid.strip()
    if not uuid:
        return None

    return PlacidTemplate.objects.filter(uuid=uuid, ativo=True).first()


def _get_compatible_slots_for_template(template_obj: PlacidTemplate):
    if not template_obj:
        return None

    qs = (
        PlacidTemplateSlot.objects.filter(
            template=template_obj,
            ativo=True,
            slot__ativo=True,
        )
        .select_related("slot")
        .order_by("ordem", "-required", "slot__label", "id")
    )
    if not qs.exists():
        return None

    return [row.slot for row in qs]



# ==========================
# HELPERS - Fallback texto legado (sem quebrar)
# ==========================
def _apply_legacy_text_fallback(page: CarouselPage, carousel_obj: Carousel, layers: dict):
    is_capa = page.is_capa()

    if is_capa:
        if "título" not in layers and "titulo" not in layers:
            if (page.titulo or "").strip():
                layers["título"] = {"text": (page.titulo or "").strip()}

        if "legenda" not in layers:
            if (page.subtitulo or "").strip():
                layers["legenda"] = {"text": (page.subtitulo or "").strip()}

        hashtags = carousel_obj.hashtags or []
        hashtag1 = hashtags[0] if len(hashtags) > 0 else ""
        hashtag2 = hashtags[1] if len(hashtags) > 1 else ""

        if "hashtag1" not in layers and hashtag1:
            layers["hashtag1"] = {"text": hashtag1}
        if "hashtag2" not in layers and hashtag2:
            layers["hashtag2"] = {"text": hashtag2}

    else:
        if "título" not in layers and "titulo" not in layers:
            if (page.subtitulo or "").strip():
                layers["título"] = {"text": (page.subtitulo or "").strip()}

        if "texto" not in layers:
            if (page.texto or "").strip():
                layers["texto"] = {"text": (page.texto or "").strip()}

# ==========================
# HELPERS - LAYERS PLACID (IMAGEM + TEXTO + UPLOAD)
# ==========================
def _apply_page_dynamic_layers(request, page, layers):
    uploads = (
        CarouselPageSlotUpload.objects.filter(page=page)
        .select_related("slot")
    )
    for u in uploads:
        if not u.slot:
            continue
        if not _slot_is_image_custom(u.slot):
            continue
        if not getattr(u, "image", None):
            continue

        image_url = request.build_absolute_uri(u.image.url)
        layers[u.slot.code] = {"image": image_url}

    selections = (
        CarouselPageSlotSelection.objects.filter(page=page)
        .select_related("slot", "asset")
    )
    for sel in selections:
        if not sel.slot:
            continue
        if not _slot_is_image_static(sel.slot) or _slot_is_image_custom(sel.slot):
            continue
        if sel.asset and sel.asset.image:
            image_url = request.build_absolute_uri(sel.asset.image.url)
            layers[sel.slot.code] = {"image": image_url}

    texts = (
        CarouselPageSlotText.objects.filter(page=page, slot__ativo=True)
        .select_related("slot")
    )
    for t in texts:
        if not t.slot:
            continue
        if not _slot_is_text(t.slot):
            continue
        if (t.value or "").strip():
            layers[t.slot.code] = {"text": t.value.strip()}

    # Compat: título/titulo
    if "titulo" in layers and "título" not in layers:
        layers["título"] = layers["titulo"]
    if "título" in layers and "titulo" not in layers:
        layers["titulo"] = layers["título"]

    # IMPORTANTE:
    # Não injeta "rodape" automaticamente.
    # Se o template Placid tiver rodapé fixo, ele já aparece.
    # Se o rodapé for um slot, ele deve ser preenchido via seleção/upload.

def _create_empty_carousel_for_user(*, user, tipo: CarouselType, total_paginas: int = 5) -> Carousel:
    """
    Cria um carrossel vazio e já cria as páginas.
    Se existir o campo Carousel.cliente, ele é preenchido com tipo.cliente (quando houver).
    """
    create_kwargs = dict(
        user=user,
        tipo=tipo,
        original_text="",
        total_paginas=total_paginas,
        legenda="",
        hashtags=[],
        raw_json=None,
    )

    # Se seu model Carousel tem FK cliente, preenche com o cliente do tipo
    try:
        if _has_field(Carousel, "cliente") and getattr(tipo, "cliente_id", None):
            create_kwargs["cliente_id"] = tipo.cliente_id
    except Exception:
        pass

    carousel = Carousel.objects.create(**create_kwargs)

    pages = []
    for i in range(total_paginas):
        pages.append(
            CarouselPage(
                carousel=carousel,
                index=i,
                pagina_label=("Capa" if i == 0 else f"{i+1}"),
                titulo="",
                subtitulo="",
                texto="",
            )
        )
    CarouselPage.objects.bulk_create(pages)

    return carousel


def _reindex_carousel_pages(carousel: Carousel):
    """
    Garante que os indexes das páginas fiquem sequenciais (0..n-1).
    Mantém a ordem atual por index/id.
    """
    pages = list(carousel.pages.order_by("index", "id"))
    for i, p in enumerate(pages):
        if p.index != i:
            p.index = i
            p.save(update_fields=["index"])


@transaction.atomic
def _add_carousel_page(carousel: Carousel) -> CarouselPage:
    """
    Cria uma nova página interna no final do carrossel.
    """
    max_index = carousel.pages.aggregate(m=Max("index")).get("m")
    next_index = 0 if max_index is None else int(max_index) + 1

    page = CarouselPage.objects.create(
        carousel=carousel,
        index=next_index,
        titulo="",
        subtitulo="",
        texto="",
    )
    return page


@transaction.atomic
def _delete_carousel_page(carousel: Carousel, page_id: int) -> bool:
    """
    Remove uma página e limpa dados relacionados (textos/uploads/seleções).
    Não permite apagar a capa (index=0).
    Retorna True se deletou, False se bloqueou.
    """
    page = carousel.pages.filter(id=page_id).first()
    if not page:
        return False

    # Não deixa remover a capa
    if page.index == 0:
        return False

    # limpa relações (se existirem no seu app)
    CarouselPageSlotSelection.objects.filter(page=page).delete()

    # estes models existem no seu projeto (você já está usando na geração/salvamento)
    try:
        CarouselPageSlotText.objects.filter(page=page).delete()
    except Exception:
        pass

    try:
        CarouselPageSlotUpload.objects.filter(page=page).delete()
    except Exception:
        pass

    # remove a página
    page.delete()

    # reindexa
    _reindex_carousel_pages(carousel)
    return True

# ==========================
# HELPERS - PERSISTÊNCIA (placid_images por carrossel)
# ==========================
def _session_get_placid_images_dict(session):
    data = session.get("placid_images_by_carousel")
    if not isinstance(data, dict):
        return {}
    return data


def _safe_int(value):
    try:
        return int(value)
    except Exception:
        return None


def _normalize_placid_images_list(images_list):
    """
    Mantém apenas dicts (cópia rasa), para evitar gravar estruturas inválidas no banco.
    """
    if not isinstance(images_list, list):
        return []
    return [dict(item) for item in images_list if isinstance(item, dict)]


def _normalize_legacy_placid_images_bucket(bucket, carousel_id):
    normalized_by_index = {}
    page_index_by_id = {}
    page_label_by_index = {}

    try:
        for page in CarouselPage.objects.only("id", "index", "pagina_label").filter(carousel_id=carousel_id):
            idx = int(page.index)
            page_index_by_id[int(page.id)] = idx
            page_label_by_index[idx] = page.pagina_label or ("Capa" if idx == 0 else str(idx + 1))
    except Exception:
        pass

    items = bucket.items() if isinstance(bucket, dict) else enumerate(bucket) if isinstance(bucket, list) else []
    for raw_key, raw_item in items:
        if not isinstance(raw_item, dict):
            continue

        item = dict(raw_item)
        indice = (
            _safe_int(item.get("indice"))
            if item.get("indice") is not None
            else _safe_int(item.get("page_index"))
        )
        if indice is None:
            indice = _safe_int(item.get("index"))
        if indice is None:
            indice = _safe_int(item.get("i"))
        if indice is None:
            key_int = _safe_int(raw_key)
            if key_int is not None and key_int in page_index_by_id:
                indice = page_index_by_id[key_int]
            else:
                indice = key_int
        if indice is None:
            continue

        item["indice"] = int(indice)
        item["pagina"] = item.get("pagina") or page_label_by_index.get(
            int(indice),
            "Capa" if int(indice) == 0 else str(int(indice) + 1),
        )
        normalized_by_index[int(indice)] = item

    return [normalized_by_index[idx] for idx in sorted(normalized_by_index.keys())]


def _load_placid_images_from_carousel_raw(carousel_id):
    """
    Snapshot persistente no próprio Carousel.raw_json.
    """
    try:
        carousel_obj = Carousel.objects.only("id", "raw_json").filter(pk=carousel_id).first()
    except Exception:
        return []

    if not carousel_obj:
        return []

    raw = carousel_obj.raw_json if isinstance(carousel_obj.raw_json, dict) else {}
    imgs = raw.get("_placid_images")
    return _normalize_placid_images_list(imgs)


def _load_placid_images_from_legacy_session(request, carousel_id):
    if request is None or not hasattr(request, "session"):
        return []

    bucket = _session_get_placid_images_dict(request.session).get(str(carousel_id))
    return _normalize_legacy_placid_images_bucket(bucket, carousel_id)


def _persist_placid_images_in_carousel_raw(carousel_id, images_list):
    normalized = _normalize_placid_images_list(images_list)
    try:
        carousel_obj = Carousel.objects.only("id", "raw_json").filter(pk=carousel_id).first()
    except Exception:
        return

    if not carousel_obj:
        return

    raw = carousel_obj.raw_json if isinstance(carousel_obj.raw_json, dict) else {}
    raw["_placid_images"] = normalized
    try:
        Carousel.objects.filter(pk=carousel_obj.pk).update(raw_json=raw)
    except Exception:
        pass


def _get_placid_images_for_carousel(request, carousel_id):
    """
    Retorna lista de imagens do Placid APENAS para este carrossel.
    Fonte de verdade: banco (Carousel.raw_json["_placid_images"]).

    O parâmetro request é mantido por compatibilidade de assinatura.
    """
    db_images = _load_placid_images_from_carousel_raw(carousel_id)
    if db_images:
        return db_images

    legacy_images = _load_placid_images_from_legacy_session(request, carousel_id)
    if legacy_images:
        _persist_placid_images_in_carousel_raw(carousel_id, legacy_images)
        return legacy_images

    return []

def _set_placid_images_for_carousel(request, carousel_id, images_list):
    normalized = _normalize_placid_images_list(images_list)
    _persist_placid_images_in_carousel_raw(carousel_id, normalized)
    if request is None or not hasattr(request, "session"):
        return

    bucket = _session_get_placid_images_dict(request.session)
    bucket[str(carousel_id)] = normalized
    request.session["placid_images_by_carousel"] = bucket
    request.session.modified = True

def _upsert_placid_image_for_carousel(request, carousel_id, indice, payload_dict):
    """
    Atualiza (ou insere) uma imagem (por indice) na lista persistida do carrossel.
    """
    images = _get_placid_images_for_carousel(request, carousel_id)
    updated = False

    for img in images:
        if img.get("indice") == indice:
            img.update(payload_dict)
            updated = True
            break

    if not updated:
        images.append(payload_dict)

    _set_placid_images_for_carousel(request, carousel_id, images)
    return images

from .models import Carousel, CarouselPage, CarouselType

DEFAULT_N8N_WEBHOOK_URL = (getattr(settings, "N8N_WEBHOOK_URL", "") or "").strip()

def _try_parse_template_from_webhook_value(raw):
    """
    Para o seu caso: webhook manda template_uuid.

    Aceita também id numérico por segurança (não atrapalha).
    Retorna um PlacidTemplate ou None.
    """
    if raw is None:
        return None

    s = str(raw).strip()
    if not s:
        return None

    if s.isdigit():
        try:
            return PlacidTemplate.objects.filter(id=int(s), ativo=True).first()
        except Exception:
            return None

    return PlacidTemplate.objects.filter(uuid=s, ativo=True).first()


def create_carousel_from_text(
    *,
    request,
    texto: str,
    tipo: CarouselType | None = None,
) -> Carousel:
    """
    Cria um Carousel + CarouselPages a partir de um texto chamando o n8n,
    e já inicializa o snapshot de imagens persistido no banco.

    NOVO (SEM QUEBRAR):
      - Se cada pagina vier com template_uuid, salva em page.placid_template (se o campo existir).
      - Se não vier, tudo segue com fallback legado (capa/interno) normalmente.

    Retorna o Carousel criado ou levanta ValueError/RuntimeError.
    """
    texto = (texto or "").strip()
    if not texto:
        raise ValueError("Texto vazio.")

    tipo_final = tipo or CarouselType.objects.filter(ativo=True).order_by("id").first()
    if not tipo_final:
        raise RuntimeError("Nenhum tipo de carrossel ativo encontrado. Crie/ative um tipo antes de gerar.")

    webhook_url = (tipo_final.n8n_webhook_url or "").strip() or DEFAULT_N8N_WEBHOOK_URL

    if not webhook_url:
        raise RuntimeError("Webhook do n8n não configurado para este tipo nem no ambiente.")

    try:
        response = requests.post(webhook_url, json={"texto": texto}, timeout=60)
        response.raise_for_status()
    except requests.RequestException as e:
        raise RuntimeError(f"Erro ao comunicar com o n8n: {e}")

    try:
        data = response.json()
    except json.JSONDecodeError:
        raise RuntimeError("Resposta do n8n não é JSON.")

    if not isinstance(data, list) or not data or "output" not in data[0]:
        raise RuntimeError("Resposta inesperada do n8n (estrutura).")

    output_raw = data[0]["output"]
    try:
        if isinstance(output_raw, (dict, list)):
            parsed = output_raw
        elif isinstance(output_raw, (bytes, bytearray)):
            parsed = json.loads(output_raw.decode("utf-8", "ignore"))
        else:
            parsed = json.loads(output_raw)
    except Exception:
        raise RuntimeError("Campo 'output' não pôde ser convertido em JSON.")

    # tolera payloads do n8n que já vêm como lista com 1 dict
    if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict) and "carousel" in parsed[0]:
        parsed = parsed[0]

    carousel_json = parsed.get("carousel")
    if not carousel_json:
        raise RuntimeError("JSON final não contém 'carousel'.")

    total_paginas = carousel_json.get("total_paginas") or 0
    paginas = carousel_json.get("paginas", []) or []
    legenda = carousel_json.get("legenda", "") or ""
    hashtags = carousel_json.get("hashtags", []) or []

    carousel_obj = Carousel.objects.create(
        user=request.user if getattr(request, "user", None) and request.user.is_authenticated else None,
        original_text=texto,
        total_paginas=total_paginas,
        legenda=legenda,
        hashtags=hashtags,
        raw_json=carousel_json,
        tipo=tipo_final,
    )

    for idx, pagina in enumerate(paginas):
        pagina_label = pagina.get("pagina")

        # NOVO: template_uuid vindo do webhook
        tpl = None
        if isinstance(pagina, dict) and "template_uuid" in pagina:
            tpl = _try_parse_template_from_webhook_value(pagina.get("template_uuid"))

        if pagina_label == "Capa":
            page_obj = CarouselPage.objects.create(
                carousel=carousel_obj,
                index=idx,
                pagina_label="Capa",
                titulo=pagina.get("titulo", "") or "",
                subtitulo=pagina.get("subtitulo", "") or "",
                texto=pagina.get("texto", "") or "",
            )
        else:
            page_obj = CarouselPage.objects.create(
                carousel=carousel_obj,
                index=idx,
                pagina_label=str(pagina_label),
                titulo="",
                subtitulo=pagina.get("subtitulo", "") or "",
                texto=pagina.get("texto", "") or "",
            )

        # salva template na página (somente se o campo existir no seu model)
        try:
            if tpl and _has_field(CarouselPage, "placid_template"):
                page_obj.placid_template = tpl
                page_obj.save(update_fields=["placid_template"])
        except Exception:
            pass

        _seed_slot_texts_from_webhook(carousel_json, pagina, page_obj)

    request.session["carrossel_id"] = carousel_obj.id
    _set_placid_images_for_carousel(request, carousel_obj.id, [])

    return carousel_obj

def _try_parse_template_from_webhook_value(raw):
    """
    Aceita:
      - uuid (str)
      - id numérico (str/int)
    Retorna um PlacidTemplate ou None.
    """
    if raw is None:
        return None

    s = str(raw).strip()
    if not s:
        return None

    if s.isdigit():
        try:
            return PlacidTemplate.objects.filter(id=int(s), ativo=True).first()
        except Exception:
            return None

    return PlacidTemplate.objects.filter(uuid=s, ativo=True).first()


def _get_page_role_for_type(carousel_type: CarouselType, page, total_pages: int) -> str:
    """
    Define role default para tipo.kind (single|carrossel).
    Se não existir kind (legado), assume carrossel.
    """
    kind = (getattr(carousel_type, "kind", "") or "").strip() or CarouselType.KIND_CARROSSEL

    if kind == CarouselType.KIND_SINGLE:
        return CarouselTypeTemplate.ROLE_SINGLE

    # carrossel
    if total_pages <= 0:
        total_pages = 1

    idx = int(getattr(page, "index", 0) or 0)
    if idx == 0:
        return CarouselTypeTemplate.ROLE_INICIO
    if idx >= (total_pages - 1):
        return CarouselTypeTemplate.ROLE_FIM
    return CarouselTypeTemplate.ROLE_MEIO


def _get_first_active_template_by_role(carousel_type: CarouselType, role: str):
    if not carousel_type or not role:
        return None

    rel = (
        CarouselTypeTemplate.objects.filter(
            tipo=carousel_type,
            role=role,
            ativo=True,
            template__ativo=True,
        )
        .select_related("template")
        .order_by("ordem", "id")
        .first()
    )
    return rel.template if rel and rel.template else None


def _resolve_template_obj_for_page(carousel_type: CarouselType, page, total_pages: int):
    """
    NOVA prioridade, SEM quebrar legado:

    1) page.placid_template (se campo existir e estiver preenchido)
    2) defaults do tipo por kind/role (single|inicio|meio|fim)
    3) fallback legado por relacionamento (capa|interno)
    4) fallback legado por uuid no tipo (placid_template_capa/interno)
    """
    if not carousel_type or not page:
        return None

    # (1) Template persistido na página (se existir no model)
    try:
        if hasattr(page, "placid_template_id") and getattr(page, "placid_template_id", None):
            tpl = getattr(page, "placid_template", None)
            if tpl and getattr(tpl, "ativo", True):
                return tpl
    except Exception:
        pass

    # (2) Defaults novos
    role = _get_page_role_for_type(carousel_type, page, total_pages)
    tpl = _get_first_active_template_by_role(carousel_type, role)
    if tpl:
        return tpl

    # (3) Relacionamentos legados (capa/interno)
    is_capa = False
    try:
        is_capa = bool(page.is_capa())
    except Exception:
        try:
            is_capa = int(getattr(page, "index", 0) or 0) == 0
        except Exception:
            is_capa = False

    legacy_role = CarouselTypeTemplate.ROLE_CAPA if is_capa else CarouselTypeTemplate.ROLE_INTERNO
    tpl = _get_first_active_template_by_role(carousel_type, legacy_role)
    if tpl:
        return tpl

    # (4) UUID legado no tipo
    uuid = (carousel_type.placid_template_capa if is_capa else carousel_type.placid_template_interno) or ""
    uuid = uuid.strip()
    if not uuid:
        return None

    return PlacidTemplate.objects.filter(uuid=uuid, ativo=True).first()

def _resolve_template_obj_for_page(carousel_type: CarouselType, page, total_pages: int):
    """
    RESOLUÇÃO COM FALLBACK TOTAL (não quebra legado):

    1) page.placid_template (se existir campo e estiver preenchido)
    2) relacionamentos do tipo:
       - novo (single|inicio|meio|fim) se existir
       - legado (capa|interno) sempre como fallback
    3) uuid legado no tipo (placid_template_capa/interno)

    Observação: mesmo que você ainda não tenha configurado single/inicio/meio/fim,
    isso NÃO quebra — apenas não encontra e cai no legado.
    """
    if not carousel_type or not page:
        return None

    # (1) template persistido na página (novo, opcional)
    try:
        if hasattr(page, "placid_template_id") and getattr(page, "placid_template_id", None):
            tpl = getattr(page, "placid_template", None)
            if tpl and getattr(tpl, "ativo", True):
                return tpl
    except Exception:
        pass

    # (2) defaults por relacionamento — tenta novo se existir, senão cai no legado
    kind = (getattr(carousel_type, "kind", "") or "").strip()
    if not kind:
        kind = "carrossel"  # se ainda não tiver field kind, assume carrossel

    # calcula "posição" (inicio/meio/fim) — sem rigidez; só default
    try:
        idx = int(getattr(page, "index", 0) or 0)
    except Exception:
        idx = 0

    role_candidates = []

    if kind == "single":
        role_candidates.append(getattr(CarouselTypeTemplate, "ROLE_SINGLE", "single"))
    else:
        if total_pages <= 0:
            total_pages = 1
        if idx == 0:
            role_candidates.append(getattr(CarouselTypeTemplate, "ROLE_INICIO", "inicio"))
        elif idx >= total_pages - 1:
            role_candidates.append(getattr(CarouselTypeTemplate, "ROLE_FIM", "fim"))
        else:
            role_candidates.append(getattr(CarouselTypeTemplate, "ROLE_MEIO", "meio"))

    # sempre tenta legado como fallback
    try:
        is_capa = bool(page.is_capa())
    except Exception:
        is_capa = idx == 0

    role_candidates.append(CarouselTypeTemplate.ROLE_CAPA if is_capa else CarouselTypeTemplate.ROLE_INTERNO)

    for role in role_candidates:
        rel = (
            CarouselTypeTemplate.objects.filter(
                tipo=carousel_type,
                role=role,
                ativo=True,
                template__ativo=True,
            )
            .select_related("template")
            .order_by("ordem", "id")
            .first()
        )
        if rel and rel.template:
            return rel.template

    # (3) uuid legado no tipo (último fallback)
    uuid = (carousel_type.placid_template_capa if is_capa else carousel_type.placid_template_interno) or ""
    uuid = uuid.strip()
    if not uuid:
        return None

    return PlacidTemplate.objects.filter(uuid=uuid, ativo=True).first()
