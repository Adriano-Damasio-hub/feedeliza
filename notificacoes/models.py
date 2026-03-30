from __future__ import annotations

from django.conf import settings
from django.db import models


class Notification(models.Model):
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications_sent",
    )
    cliente = models.ForeignKey(
        "clientes.Cliente",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications",
    )

    verb = models.CharField(max_length=50, blank=True, default="")
    title = models.CharField(max_length=255)
    message = models.TextField(blank=True, default="")
    url = models.CharField(max_length=500, blank=True, default="")

    target_type = models.CharField(max_length=50, blank=True, default="")
    target_id = models.PositiveIntegerField(null=True, blank=True)

    meta = models.JSONField(blank=True, default=dict)

    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["recipient", "-created_at"]),
            models.Index(fields=["recipient", "read_at", "-created_at"]),
            models.Index(fields=["cliente", "-created_at"]),
        ]

    def __str__(self) -> str:
        return f"Notification(to={self.recipient_id}, title={self.title})"

    @property
    def is_read(self) -> bool:
        return self.read_at is not None
