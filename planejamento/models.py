from __future__ import annotations

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.utils import timezone


class PlanningItem(models.Model):
    KIND_POST = "post"
    KIND_CAROUSEL = "carousel"

    KIND_CHOICES = (
        (KIND_POST, "Post"),
        (KIND_CAROUSEL, "Carrossel"),
    )

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveIntegerField()
    target = GenericForeignKey("content_type", "object_id")

    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    cliente = models.ForeignKey(
        "clientes.Cliente",
        on_delete=models.CASCADE,
        related_name="planning_items",
    )

    planned_date = models.DateField(null=True, blank=True)
    planned_time = models.TimeField(null=True, blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="planning_created",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="planning_updated",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Planejamento"
        verbose_name_plural = "Planejamentos"
        unique_together = ("content_type", "object_id")
        indexes = [
            models.Index(fields=["planned_date"]),
            models.Index(fields=["cliente", "planned_date"]),
            models.Index(fields=["kind", "planned_date"]),
        ]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} #{self.object_id}"

    @classmethod
    def get_for_target(cls, target):
        if not target or not getattr(target, "id", None):
            return None
        ct = ContentType.objects.get_for_model(target, for_concrete_model=False)
        return cls.objects.filter(content_type=ct, object_id=target.id).first()

    def planned_label(self) -> str:
        if self.planned_date and self.planned_time:
            return f"{self.planned_date.strftime('%d/%m/%Y')} {self.planned_time.strftime('%H:%M')}"
        if self.planned_date:
            return self.planned_date.strftime('%d/%m/%Y')
        if self.planned_time:
            return self.planned_time.strftime('%H:%M')
        return "—"

    def planned_datetime(self):
        if self.planned_date and self.planned_time:
            return timezone.make_aware(
                timezone.datetime.combine(self.planned_date, self.planned_time)
            )
        return None
