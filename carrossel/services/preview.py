from typing import Dict, Any, List, Optional, Tuple

from django.shortcuts import get_object_or_404

from ..models import (
    Carousel,
    CarouselPage,
    PlacidSlot,
    CarouselPageSlotSelection,
    CarouselPageSlotText,
    CarouselPageSlotUpload,
)
from .templates import get_template_obj_for_page, get_compatible_slots_for_template
from .slots import (
    slot_is_image_custom,
    slot_is_image_static,
    slot_is_text,
    compute_missing_required_for_page,
    build_assets_by_slot_id,
)


def build_preview_context(carrossel_id: int, placid_images: List[dict]) -> Dict[str, Any]:
    carousel_obj = get_object_or_404(
        Carousel.objects.prefetch_related("pages").select_related("tipo"),
        pk=carrossel_id,
    )

    pages_qs = list(carousel_obj.pages.order_by("index"))

    slots_master = list(PlacidSlot.objects.filter(ativo=True))
    slots_master_by_id = {s.id: s for s in slots_master}

    assets_by_slot_id = build_assets_by_slot_id()

    selections = (
        CarouselPageSlotSelection.objects.filter(page__in=pages_qs)
        .select_related("slot", "asset", "page")
    )
    selection_map = {(sel.page_id, sel.slot_id): sel.asset_id for sel in selections}

    texts = (
        CarouselPageSlotText.objects.filter(page__in=pages_qs)
        .select_related("slot", "page")
    )
    text_map = {(t.page_id, t.slot_id): (t.value or "") for t in texts}

    uploads = (
        CarouselPageSlotUpload.objects.filter(page__in=pages_qs)
        .select_related("slot", "page")
    )
    upload_map = {(u.page_id, u.slot_id): u for u in uploads}

    paginas_dict: List[Dict[str, Any]] = []
    any_missing_required = False

    for page in pages_qs:
        is_capa = page.is_capa()

        template_obj = get_template_obj_for_page(carousel_obj.tipo, is_capa)
        compatible_slots = get_compatible_slots_for_template(template_obj)
        show_legacy_fields = (compatible_slots is None)

        missing_required = compute_missing_required_for_page(page, template_obj) if template_obj else []
        missing_required_set = set(missing_required)

        has_missing_required = bool(missing_required)
        if has_missing_required:
            any_missing_required = True

        if compatible_slots is None:
            slots_to_render = slots_master
        else:
            slots_to_render = [slots_master_by_id.get(s.id, s) for s in compatible_slots]

        slots_data = []
        for slot in slots_to_render:
            if slot_is_image_static(slot) and not slot_is_image_custom(slot):
                assets = assets_by_slot_id.get(slot.id, [])
            else:
                assets = []

            slots_data.append(
                {
                    "slot": slot,
                    "assets": assets,
                    "selected_asset_id": selection_map.get((page.id, slot.id)),
                    "selected_text": text_map.get((page.id, slot.id), ""),
                    "uploaded": upload_map.get((page.id, slot.id)),
                    "is_missing_required": (slot.id in missing_required_set),
                }
            )

        if is_capa:
            paginas_dict.append(
                {
                    "pagina": "Capa",
                    "titulo": page.titulo,
                    "subtitulo": page.subtitulo,
                    "page_id": page.id,
                    "slots": slots_data,
                    "foto": getattr(page, "foto", None),
                    "show_legacy_fields": show_legacy_fields,
                    "missing_required": missing_required,
                    "has_missing_required": has_missing_required,
                    "template_obj": template_obj,
                }
            )
        else:
            paginas_dict.append(
                {
                    "pagina": page.index + 1,
                    "subtitulo": page.subtitulo,
                    "texto": page.texto,
                    "page_id": page.id,
                    "slots": slots_data,
                    "show_legacy_fields": show_legacy_fields,
                    "missing_required": missing_required,
                    "has_missing_required": has_missing_required,
                    "template_obj": template_obj,
                }
            )

    capa = None
    paginas_internas = []
    for p in paginas_dict:
        if p["pagina"] == "Capa" and capa is None:
            capa = p
        else:
            paginas_internas.append(p)

    return {
        "total_paginas": carousel_obj.total_paginas,
        "capa": capa,
        "paginas": paginas_internas,
        "legenda": carousel_obj.legenda,
        "hashtags": carousel_obj.hashtags,
        "placid_images": placid_images,
        "carousel_obj": carousel_obj,
        "any_missing_required": any_missing_required,
    }
