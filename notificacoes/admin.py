from django.contrib import admin

from .models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("id", "recipient", "actor", "cliente", "verb", "title", "created_at", "read_at")
    list_filter = ("verb", "created_at", "read_at", "cliente")
    search_fields = ("title", "message", "recipient__username", "actor__username")
    ordering = ("-created_at", "-id")
