from __future__ import annotations

from datetime import timedelta

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.urls import reverse

from .models import Notification

try:
    import requests
except Exception:  # pragma: no cover
    requests = None


def _safe_str(value) -> str:
    if value is None:
        return ""
    try:
        return str(value)
    except Exception:
        return ""


def _actor_display(user) -> str:
    if not user:
        return "Sistema"
    try:
        full = (user.get_full_name() or "").strip()
    except Exception:
        full = ""
    try:
        username = (user.get_username() or "").strip()
    except Exception:
        username = ""
    return full or username or "Sistema"


def _actor_name_from_id(actor_id: int | None) -> str:
    if not actor_id:
        return "Sistema"
    User = get_user_model()
    user = User.objects.filter(id=actor_id).first()
    return _actor_display(user)


def _human_join(items: list[str]) -> str:
    items = [i for i in items if i]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} e {items[1]}"
    return ", ".join(items[:-1]) + f" e {items[-1]}"


def _get_cliente_ids_for_recipients(cliente_id: int) -> list[int]:
    ClienteUser = apps.get_model("clientes", "ClienteUser")
    return list(
        ClienteUser.objects.filter(cliente_id=cliente_id, ativo=True, cliente__ativo=True)
        .values_list("user_id", flat=True)
        .distinct()
    )


def _dispatch_notification(notification: Notification):
    webhook_url = getattr(settings, "NOTIFICATIONS_WEBHOOK_URL", "")
    if webhook_url and requests:
        payload = {
            "id": notification.id,
            "recipient_id": notification.recipient_id,
            "actor_id": notification.actor_id,
            "cliente_id": notification.cliente_id,
            "verb": notification.verb,
            "title": notification.title,
            "message": notification.message,
            "url": notification.url,
            "target_type": notification.target_type,
            "target_id": notification.target_id,
            "created_at": notification.created_at.isoformat() if notification.created_at else None,
        }
        try:
            requests.post(webhook_url, json=payload, timeout=5)
        except Exception:
            pass

    if getattr(settings, "NOTIFICATIONS_SEND_EMAIL", False):
        try:
            from django.core.mail import send_mail

            recipient_email = notification.recipient.email
            if recipient_email:
                send_mail(
                    subject=notification.title,
                    message=f"{notification.message}\n\n{notification.url}",
                    from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
                    recipient_list=[recipient_email],
                    fail_silently=True,
                )
        except Exception:
            pass


def notify_client_users(
    *,
    cliente_id: int,
    actor_id: int | None,
    verb: str,
    title: str,
    message: str,
    url: str = "",
    target_type: str = "",
    target_id: int | None = None,
    meta: dict | None = None,
) -> list[Notification]:
    if not cliente_id:
        return []

    recipients = _get_cliente_ids_for_recipients(cliente_id)
    if actor_id:
        recipients = [uid for uid in recipients if uid != actor_id]

    if not recipients:
        return []

    notifications = [
        Notification(
            recipient_id=uid,
            actor_id=actor_id,
            cliente_id=cliente_id,
            verb=verb or "",
            title=title,
            message=message or "",
            url=url or "",
            target_type=target_type or "",
            target_id=target_id,
            meta=meta or {},
        )
        for uid in recipients
    ]

    created = Notification.objects.bulk_create(notifications)
    for item in created:
        _dispatch_notification(item)

    return created


def _approval_label(value: str) -> str:
    mapping = {
        "pending": "Pendente",
        "approved": "Aprovado",
        "rejected": "Rejeitado",
        "redo": "Refazer",
    }
    return mapping.get(value, value or "")


def _post_field_label(field: str) -> str:
    mapping = {
        "title": "o título",
        "content": "o conteúdo",
        "excerpt": "o resumo",
        "status": "o status",
        "featured_image": "a imagem destacada",
        "featured_image_url": "a imagem destacada (URL)",
        "categories": "as categorias",
        "slug": "o slug",
        "new_category": "a nova categoria",
        "approval_status": "o status de aprovação",
        "approval_comment": "o comentário de aprovação",
    }
    return mapping.get(field or "", field or "o post")


def _carousel_field_label(field: str) -> str:
    mapping = {
        "page": "a página",
        "pages_order": "a ordem das páginas",
        "legenda": "a legenda",
        "hashtags": "as hashtags",
        "template_uuid": "o template",
        "slot_text": "o texto do slot",
        "slot_upload": "a imagem do slot",
        "approval_status": "o status de aprovação",
        "approval_comment": "o comentário de aprovação",
    }
    return mapping.get(field or "", field or "o carrossel")


def _find_recent_notification(*, recipient_id: int, actor_id: int | None, verb: str, target_type: str, target_id: int | None):
    since = timezone.now() - timedelta(seconds=20)
    return (
        Notification.objects.filter(
            recipient_id=recipient_id,
            actor_id=actor_id,
            verb=verb or "",
            target_type=target_type or "",
            target_id=target_id,
            read_at__isnull=True,
            created_at__gte=since,
        )
        .order_by("-created_at", "-id")
        .first()
    )


def _upsert_coalesced_notification(
    *,
    recipient_id: int,
    actor_id: int | None,
    verb: str,
    title: str,
    message_builder,
    url: str,
    target_type: str,
    target_id: int | None,
    meta_updates: dict,
):
    existing = _find_recent_notification(
        recipient_id=recipient_id,
        actor_id=actor_id,
        verb=verb,
        target_type=target_type,
        target_id=target_id,
    )
    if existing:
        meta = existing.meta or {}
        if "fields" in meta_updates:
            fields = list(meta.get("fields") or [])
            for item in meta_updates.get("fields") or []:
                if item and item not in fields:
                    fields.append(item)
            meta["fields"] = fields
        if "fields_raw" in meta_updates:
            fields_raw = list(meta.get("fields_raw") or [])
            for item in meta_updates.get("fields_raw") or []:
                if item and item not in fields_raw:
                    fields_raw.append(item)
            meta["fields_raw"] = fields_raw
        if meta_updates.get("approval_status"):
            meta["approval_status"] = meta_updates.get("approval_status")
        existing.meta = meta
        existing.title = title
        existing.message = message_builder(meta)
        if url:
            existing.url = url
        existing.save(update_fields=["meta", "title", "message", "url"])
        return existing

    notification = Notification.objects.create(
        recipient_id=recipient_id,
        actor_id=actor_id,
        cliente_id=meta_updates.get("cliente_id"),
        verb=verb or "",
        title=title,
        message=message_builder(meta_updates),
        url=url or "",
        target_type=target_type or "",
        target_id=target_id,
        meta=meta_updates or {},
    )
    _dispatch_notification(notification)
    return notification


def notify_from_post_log(log) -> list[Notification]:
    post = getattr(log, "post", None)
    if not post or not getattr(post, "cliente_id", None):
        return []

    actor_name = _actor_display(getattr(log, "user", None))
    title_text = _safe_str(getattr(post, "title", "")) or "(sem título)"
    title = f"Post #{post.id} — {title_text}"
    url = reverse("wordpress:post_logs", args=[post.id])
    action_create = getattr(log.__class__, "ACTION_CREATE", "create")
    action_publish = getattr(log.__class__, "ACTION_PUBLISH", "publish")
    action_approval = getattr(log.__class__, "ACTION_APPROVAL", "approval")

    if log.action == action_create:
        message = f"{actor_name} criou um post no blog."
        return notify_client_users(
            cliente_id=post.cliente_id,
            actor_id=log.user_id,
            verb="post.create",
            title=title,
            message=message,
            url=url,
            target_type="post",
            target_id=post.id,
            meta={"log_id": log.id, "where": log.where, "field": log.field},
        )

    if log.action == action_publish:
        message = f"{actor_name} publicou o post no blog."
        return notify_client_users(
            cliente_id=post.cliente_id,
            actor_id=log.user_id,
            verb="post.publish",
            title=title,
            message=message,
            url=url,
            target_type="post",
            target_id=post.id,
            meta={"log_id": log.id, "where": log.where, "field": log.field},
        )

    if log.action == action_approval:
        status_label = _approval_label(log.new_value) if log.field == "approval_status" else ""

        def message_builder(meta):
            fields = meta.get("fields_raw") or []
            status = meta.get("approval_status") or status_label
            if status == "Aprovado":
                base = f"{actor_name} aprovou o post."
            elif status == "Rejeitado":
                base = f"{actor_name} rejeitou o post."
            elif status == "Refazer":
                base = f"{actor_name} pediu ajustes no post."
            elif status == "Pendente":
                base = f"{actor_name} marcou o post como pendente."
            else:
                base = f"{actor_name} atualizou a aprovação do post."

            if "approval_comment" in fields:
                base = base.rstrip(".") + " e deixou um comentário."
            return base

        recipients = _get_cliente_ids_for_recipients(post.cliente_id)
        if log.user_id:
            recipients = [uid for uid in recipients if uid != log.user_id]
        results = []
        for uid in recipients:
            results.append(
                _upsert_coalesced_notification(
                    recipient_id=uid,
                    actor_id=log.user_id,
                    verb="post.approval",
                    title=title,
                    message_builder=message_builder,
                    url=url,
                    target_type="post",
                    target_id=post.id,
                    meta_updates={
                        "cliente_id": post.cliente_id,
                        "fields": [_post_field_label(log.field)],
                        "fields_raw": [log.field],
                        "approval_status": status_label,
                        "log_id": log.id,
                        "where": log.where,
                        "field": log.field,
                    },
                )
            )
        return results

    field_label = _post_field_label(log.field)

    def update_message_builder(meta):
        fields = meta.get("fields") or []
        if not fields:
            return f"{actor_name} atualizou o post."
        if len(fields) == 1:
            return f"{actor_name} atualizou {fields[0]} do post."
        return f"{actor_name} atualizou {len(fields)} campos do post: {_human_join(fields)}."

    recipients = _get_cliente_ids_for_recipients(post.cliente_id)
    if log.user_id:
        recipients = [uid for uid in recipients if uid != log.user_id]
    results = []
    for uid in recipients:
        results.append(
            _upsert_coalesced_notification(
                recipient_id=uid,
                actor_id=log.user_id,
                verb="post.update",
                title=title,
                message_builder=update_message_builder,
                url=url,
                target_type="post",
                target_id=post.id,
                meta_updates={
                    "cliente_id": post.cliente_id,
                    "fields": [field_label],
                    "log_id": log.id,
                    "where": log.where,
                    "field": log.field,
                },
            )
        )
    return results


def notify_from_carousel_log(log) -> list[Notification]:
    carousel = getattr(log, "carousel", None)
    if not carousel:
        return []

    cliente_id = getattr(carousel, "cliente_id", None) or getattr(getattr(carousel, "tipo", None), "cliente_id", None)
    if not cliente_id:
        return []

    actor_name = _actor_display(getattr(log, "user", None))
    title = f"Carrossel #{carousel.id}"
    url = reverse("carrossel:logs", args=[carousel.id])
    action_create = getattr(log.__class__, "ACTION_CREATE", "create")
    action_publish = getattr(log.__class__, "ACTION_PUBLISH", "publish")
    action_approval = getattr(log.__class__, "ACTION_APPROVAL", "approval")

    if log.action == action_create:
        message = f"{actor_name} criou um carrossel."
        return notify_client_users(
            cliente_id=cliente_id,
            actor_id=log.user_id,
            verb="carousel.create",
            title=title,
            message=message,
            url=url,
            target_type="carousel",
            target_id=carousel.id,
            meta={"log_id": log.id, "where": log.where, "field": log.field},
        )

    if log.action == action_publish:
        message = f"{actor_name} publicou o carrossel nas redes sociais."
        return notify_client_users(
            cliente_id=cliente_id,
            actor_id=log.user_id,
            verb="carousel.publish",
            title=title,
            message=message,
            url=url,
            target_type="carousel",
            target_id=carousel.id,
            meta={"log_id": log.id, "where": log.where, "field": log.field},
        )

    if log.action == action_approval:
        status_label = _approval_label(log.new_value) if log.field == "approval_status" else ""

        def message_builder(meta):
            fields = meta.get("fields_raw") or []
            status = meta.get("approval_status") or status_label
            if status == "Aprovado":
                base = f"{actor_name} aprovou o carrossel."
            elif status == "Rejeitado":
                base = f"{actor_name} rejeitou o carrossel."
            elif status == "Refazer":
                base = f"{actor_name} pediu ajustes no carrossel."
            elif status == "Pendente":
                base = f"{actor_name} marcou o carrossel como pendente."
            else:
                base = f"{actor_name} atualizou a aprovação do carrossel."

            if "approval_comment" in fields:
                base = base.rstrip(".") + " e deixou um comentário."
            return base

        recipients = _get_cliente_ids_for_recipients(cliente_id)
        if log.user_id:
            recipients = [uid for uid in recipients if uid != log.user_id]
        results = []
        for uid in recipients:
            results.append(
                _upsert_coalesced_notification(
                    recipient_id=uid,
                    actor_id=log.user_id,
                    verb="carousel.approval",
                    title=title,
                    message_builder=message_builder,
                    url=url,
                    target_type="carousel",
                    target_id=carousel.id,
                    meta_updates={
                        "cliente_id": cliente_id,
                        "fields": [_carousel_field_label(log.field)],
                        "fields_raw": [log.field],
                        "approval_status": status_label,
                        "log_id": log.id,
                        "where": log.where,
                        "field": log.field,
                    },
                )
            )
        return results

    field_label = _carousel_field_label(log.field)

    def update_message_builder(meta):
        fields = meta.get("fields") or []
        if not fields:
            return f"{actor_name} atualizou o carrossel."
        if len(fields) == 1:
            return f"{actor_name} atualizou {fields[0]} do carrossel."
        return f"{actor_name} atualizou {len(fields)} campos do carrossel: {_human_join(fields)}."

    recipients = _get_cliente_ids_for_recipients(cliente_id)
    if log.user_id:
        recipients = [uid for uid in recipients if uid != log.user_id]
    results = []
    for uid in recipients:
        results.append(
            _upsert_coalesced_notification(
                recipient_id=uid,
                actor_id=log.user_id,
                verb="carousel.update",
                title=title,
                message_builder=update_message_builder,
                url=url,
                target_type="carousel",
                target_id=carousel.id,
                meta_updates={
                    "cliente_id": cliente_id,
                    "fields": [field_label],
                    "log_id": log.id,
                    "where": log.where,
                    "field": log.field,
                },
            )
        )
    return results


def notify_new_post(post, actor_id: int | None) -> list[Notification]:
    if not post or not getattr(post, "cliente_id", None):
        return []

    actor_name = _actor_name_from_id(actor_id)
    title_text = _safe_str(getattr(post, "title", "")) or "(sem título)"
    title = f"Post #{post.id} — {title_text}"
    message = f"{actor_name} criou um post no blog."
    url = reverse("wordpress:post_edit", args=[post.id])

    return notify_client_users(
        cliente_id=post.cliente_id,
        actor_id=actor_id,
        verb="post.create",
        title=title,
        message=message,
        url=url,
        target_type="post",
        target_id=post.id,
        meta={"source": "create"},
    )


def notify_new_carousel(carousel, actor_id: int | None) -> list[Notification]:
    if not carousel:
        return []

    cliente_id = getattr(carousel, "cliente_id", None) or getattr(getattr(carousel, "tipo", None), "cliente_id", None)
    if not cliente_id:
        return []

    actor_name = _actor_name_from_id(actor_id)
    title = f"Carrossel #{carousel.id}"
    message = f"{actor_name} criou um carrossel."
    url = reverse("carrossel:preview_id", args=[carousel.id])

    return notify_client_users(
        cliente_id=cliente_id,
        actor_id=actor_id,
        verb="carousel.create",
        title=title,
        message=message,
        url=url,
        target_type="carousel",
        target_id=carousel.id,
        meta={"source": "create"},
    )
