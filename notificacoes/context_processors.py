from __future__ import annotations

from .models import Notification


def notifications_context(request):
    user = getattr(request, "user", None)
    if not user or not getattr(user, "is_authenticated", False):
        return {
            "notification_items": [],
            "notification_unread_count": 0,
        }

    unread_count = Notification.objects.filter(recipient=user, read_at__isnull=True).count()
    items = (
        Notification.objects.filter(recipient=user)
        .select_related("actor", "cliente")
        .order_by("-created_at", "-id")[:8]
    )

    return {
        "notification_items": items,
        "notification_unread_count": unread_count,
    }
