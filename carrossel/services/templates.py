from typing import Optional, List

from ..models import CarouselType, CarouselTypeTemplate, PlacidTemplate, PlacidTemplateSlot, PlacidSlot


def get_template_uuid_for_page(carousel_type: Optional[CarouselType], is_capa: bool) -> str:
    if not carousel_type:
        return ""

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
    if rel and rel.template and (rel.template.uuid or "").strip():
        return rel.template.uuid.strip()

    if is_capa:
        return (carousel_type.placid_template_capa or "").strip()
    return (carousel_type.placid_template_interno or "").strip()


def get_template_obj_for_page(carousel_type: Optional[CarouselType], is_capa: bool) -> Optional[PlacidTemplate]:
    if not carousel_type:
        return None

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


def get_compatible_slots_for_template(template_obj: Optional[PlacidTemplate]) -> Optional[List[PlacidSlot]]:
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
