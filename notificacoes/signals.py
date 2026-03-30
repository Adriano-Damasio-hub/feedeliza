from __future__ import annotations

from django.apps import apps
from django.db.models.signals import post_save
from django.dispatch import receiver

from .services import (
    notify_from_post_log,
    notify_from_carousel_log,
    notify_new_post,
    notify_new_carousel,
)


WPPostAuditLog = apps.get_model("wordpress", "WPPostAuditLog")
CarouselAuditLog = apps.get_model("carrossel", "CarouselAuditLog")
WPPost = apps.get_model("wordpress", "WPPost")
Carousel = apps.get_model("carrossel", "Carousel")


@receiver(post_save, sender=WPPostAuditLog)
def _notify_from_post_log(sender, instance, created, **kwargs):
    if not created:
        return
    try:
        notify_from_post_log(instance)
    except Exception:
        pass


@receiver(post_save, sender=CarouselAuditLog)
def _notify_from_carousel_log(sender, instance, created, **kwargs):
    if not created:
        return
    try:
        notify_from_carousel_log(instance)
    except Exception:
        pass


@receiver(post_save, sender=WPPost)
def _notify_new_post(sender, instance, created, **kwargs):
    if not created:
        return
    try:
        # evita duplicar quando há log de criação
        if WPPostAuditLog.objects.filter(post=instance, action=WPPostAuditLog.ACTION_CREATE).exists():
            return
        notify_new_post(instance, actor_id=getattr(instance, "user_id", None))
    except Exception:
        pass


@receiver(post_save, sender=Carousel)
def _notify_new_carousel(sender, instance, created, **kwargs):
    if not created:
        return
    try:
        # evita duplicar quando houver log de criação
        if CarouselAuditLog.objects.filter(carousel=instance, action=CarouselAuditLog.ACTION_CREATE).exists():
            return
        notify_new_carousel(instance, actor_id=getattr(instance, "user_id", None))
    except Exception:
        pass
