import json
import requests
from typing import Dict, Any, Optional

from django.conf import settings

from ..models import (
    Carousel,
    CarouselPage,
    PlacidSlot,
    PlacidImageAsset,
    CarouselPageSlotSelection,
    CarouselPageSlotText,
    CarouselPageSlotUpload,
)
from .templates import get_template_uuid_for_page
from .slots import slot_is_image_custom, slot_is_image_static, slot_is_text


PLACID_ENDPOINT = "https://api.placid.app/api/rest/images"


class PlacidError(Exception):
    pass


def get_placid_api_key() -> str:
    # prioridade: settings.PLACID_API_KEY; fallback: env/settings pode ser ajustado depois
    return getattr(settings, "PLACID_API_KEY", "") or ""


def apply_legacy_text_fallback(page: CarouselPage, carousel_obj: Carousel, layers: dict) -> None:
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


def apply_page_dynamic_layers(request, page: CarouselPage, layers: dict) -> None:
    uploads = CarouselPageSlotUpload.objects.filter(page=page).select_related("slot")
    for u in uploads:
        if not u.slot:
            continue
        if not slot_is_image_custom(u.slot):
            continue
        if not getattr(u, "image", None):
            continue
        image_url = request.build_absolute_uri(u.image.url)
        layers[u.slot.code] = {"image": image_url}

    selections = CarouselPageSlotSelection.objects.filter(page=page).select_related("slot", "asset")
    for sel in selections:
        if not sel.slot:
            continue
        if not slot_is_image_static(sel.slot) or slot_is_image_custom(sel.slot):
            continue
        if sel.asset and sel.asset.image:
            image_url = request.build_absolute_uri(sel.asset.image.url)
            layers[sel.slot.code] = {"image": image_url}

    texts = CarouselPageSlotText.objects.filter(page=page, slot__ativo=True).select_related("slot")
    for t in texts:
        if not t.slot:
            continue
        if not slot_is_text(t.slot):
            continue
        if (t.value or "").strip():
            layers[t.slot.code] = {"text": t.value.strip()}

    # alias titulo/título
    if "titulo" in layers and "título" not in layers:
        layers["título"] = layers["titulo"]
    if "título" in layers and "titulo" not in layers:
        layers["titulo"] = layers["título"]

    # rodapé automático (se existir slot rodape e assets 4/5 no seu banco)
    if "rodape" not in layers:
        try:
            rodape_slot = PlacidSlot.objects.get(code="rodape", ativo=True)
        except PlacidSlot.DoesNotExist:
            rodape_slot = None

        if rodape_slot and slot_is_image_static(rodape_slot):
            slide_number = page.index + 1
            asset_id = 4 if (slide_number % 2 == 0) else 5
            try:
                asset = PlacidImageAsset.objects.get(pk=asset_id, slot=rodape_slot, ativo=True)
            except PlacidImageAsset.DoesNotExist:
                asset = None

            if asset and asset.image:
                image_url = request.build_absolute_uri(asset.image.url)
                layers["rodape"] = {"image": image_url}


def generate_image(request, carousel_obj: Carousel, page: CarouselPage, indice: int) -> Dict[str, Any]:
    api_key = get_placid_api_key()
    if not api_key:
        raise PlacidError("PLACID_API_KEY não configurada em settings.")

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    is_capa = page.is_capa()
    template_uuid = get_template_uuid_for_page(carousel_obj.tipo, is_capa)
    if not template_uuid:
        raise PlacidError("Template UUID não configurado (nem por relação, nem por fallback).")

    layers: Dict[str, Any] = {}
    apply_page_dynamic_layers(request, page, layers)
    apply_legacy_text_fallback(page, carousel_obj, layers)

    # foto legacy (se você ainda usa)
    if is_capa and getattr(page, "foto", None):
        foto_url = request.build_absolute_uri(page.foto.url)
        layers["foto"] = {"image": foto_url}

    # paginação (mantém seu comportamento)
    total_paginas = carousel_obj.total_paginas or carousel_obj.pages.count()
    slide_number = page.index + 1
    filename = f"prox_{slide_number}-{total_paginas}.png"
    relative_path = f"{settings.MEDIA_URL}placid_assets/{filename}"
    paginacao_url = request.build_absolute_uri(relative_path)
    layers["paginacao"] = {"image": paginacao_url}

    payload = {
        "template_uuid": template_uuid,
        "layers": layers,
        "create_now": True,
        "passthrough": {"pagina": page.pagina_label, "indice": indice, "carousel_id": carousel_obj.id},
    }

    try:
        resp = requests.post(PLACID_ENDPOINT, headers=headers, json=payload, timeout=60)
        resp.raise_for_status()
    except requests.RequestException as e:
        raise PlacidError(f"Erro ao chamar Placid: {e}") from e

    try:
        img_obj = resp.json()
    except json.JSONDecodeError as e:
        raise PlacidError(f"Resposta Placid não é JSON. body={resp.text}") from e

    return img_obj
