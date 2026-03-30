from typing import List, Dict, Optional, Set

from .normalization import norm_key, flatten_webhook_kv  # <<< import relativo

from ..models import (
    PlacidSlot,
    PlacidImageAsset,
    CarouselPage,
    CarouselPageSlotSelection,
    CarouselPageSlotText,
    CarouselPageSlotUpload,
    PlacidTemplate,
    PlacidTemplateSlot,
)


def slot_is_text(slot: PlacidSlot) -> bool:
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


def slot_is_image_static(slot: PlacidSlot) -> bool:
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


def slot_is_image_custom(slot: PlacidSlot) -> bool:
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


def seed_slot_texts_from_webhook(carousel_json: dict, page_payload: dict, page_obj: CarouselPage) -> None:
    kv = flatten_webhook_kv(carousel_json, page_payload)

    slots = PlacidSlot.objects.filter(ativo=True).only("id", "code", "kind")
    slots = [s for s in slots if slot_is_text(s)]

    for slot in slots:
        code_norm = norm_key(slot.code)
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


def compute_missing_required_for_page(page: CarouselPage, template_obj: Optional[PlacidTemplate]) -> List[int]:
    if not template_obj:
        return []

    required_rels = (
        PlacidTemplateSlot.objects.filter(
            template=template_obj,
            ativo=True,
            required=True,
            slot__ativo=True,
        )
        .select_related("slot")
        .only("slot_id", "slot__id", "slot__kind")
    )

    required_slot_ids = [r.slot_id for r in required_rels]
    if not required_slot_ids:
        return []

    selection_filled: Set[int] = set(
        CarouselPageSlotSelection.objects.filter(
            page=page,
            slot_id__in=required_slot_ids,
            asset__isnull=False,
        ).values_list("slot_id", flat=True)
    )

    text_filled: Set[int] = set(
        CarouselPageSlotText.objects.filter(
            page=page,
            slot_id__in=required_slot_ids,
        )
        .exclude(value__isnull=True)
        .exclude(value__exact="")
        .values_list("slot_id", flat=True)
    )

    upload_filled: Set[int] = set(
        CarouselPageSlotUpload.objects.filter(
            page=page,
            slot_id__in=required_slot_ids,
        )
        .exclude(image__isnull=True)
        .exclude(image__exact="")
        .values_list("slot_id", flat=True)
    )

    missing: List[int] = []
    for rel in required_rels:
        slot = rel.slot

        if slot_is_text(slot):
            if rel.slot_id not in text_filled:
                missing.append(rel.slot_id)
            continue

        if slot_is_image_custom(slot):
            if rel.slot_id not in upload_filled:
                missing.append(rel.slot_id)
            continue

        if slot_is_image_static(slot):
            if rel.slot_id not in selection_filled:
                missing.append(rel.slot_id)
            continue

        if rel.slot_id not in text_filled:
            missing.append(rel.slot_id)

    return missing


def build_assets_by_slot_id() -> Dict[int, List[PlacidImageAsset]]:
    assets_by_slot_id: Dict[int, List[PlacidImageAsset]] = {}
    for a in (
        PlacidImageAsset.objects.filter(ativo=True, slot__ativo=True)
        .select_related("slot")
        .order_by("name", "id")
    ):
        assets_by_slot_id.setdefault(a.slot_id, []).append(a)
    return assets_by_slot_id
