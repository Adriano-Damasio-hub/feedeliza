from django.contrib import admin
from .models import (
    PublerSettings,
    PublerWorkspace,
    PublerAccount,
    ClientePublerConfig,
    ClientePublerAccount,
    PublerAnalyticsChart,
    PublerChartSnapshot,
    PublerPostInsightsSnapshot,
    PublerHashtagInsightsSnapshot,
)


@admin.register(PublerSettings)
class PublerSettingsAdmin(admin.ModelAdmin):
    list_display = ("id", "updated_at")


@admin.register(PublerWorkspace)
class PublerWorkspaceAdmin(admin.ModelAdmin):
    list_display = ("name", "publer_id", "synced_at")
    search_fields = ("name", "publer_id")
    ordering = ("name",)


@admin.register(PublerAccount)
class PublerAccountAdmin(admin.ModelAdmin):
    list_display = ("provider", "name", "publer_id", "workspace", "synced_at")
    list_filter = ("provider", "workspace")
    search_fields = ("name", "social_id", "publer_id")
    ordering = ("provider", "name")


@admin.register(ClientePublerConfig)
class ClientePublerConfigAdmin(admin.ModelAdmin):
    list_display = ("cliente", "workspace", "enabled", "updated_at")
    list_filter = ("enabled", "workspace")
    search_fields = ("cliente__nome", "cliente__id")


@admin.register(ClientePublerAccount)
class ClientePublerAccountAdmin(admin.ModelAdmin):
    list_display = ("config", "provider", "account", "is_default", "created_at")
    list_filter = ("provider", "is_default")


@admin.register(PublerAnalyticsChart)
class PublerAnalyticsChartAdmin(admin.ModelAdmin):
    list_display = ("chart_id", "title", "group_id", "workspace", "synced_at")
    list_filter = ("group_id", "workspace")
    search_fields = ("chart_id", "title")


@admin.register(PublerChartSnapshot)
class PublerChartSnapshotAdmin(admin.ModelAdmin):
    list_display = ("chart_id", "account", "period_days", "date_from", "date_to", "synced_at")
    list_filter = ("period_days", "account__workspace")
    search_fields = ("chart_id", "account__name", "account__publer_id")


@admin.register(PublerPostInsightsSnapshot)
class PublerPostInsightsSnapshotAdmin(admin.ModelAdmin):
    list_display = ("account", "period_days", "date_from", "date_to", "synced_at")
    list_filter = ("period_days", "account__workspace")
    search_fields = ("account__name", "account__publer_id")


@admin.register(PublerHashtagInsightsSnapshot)
class PublerHashtagInsightsSnapshotAdmin(admin.ModelAdmin):
    list_display = ("account", "period_days", "date_from", "date_to", "synced_at")
    list_filter = ("period_days", "account__workspace")
    search_fields = ("account__name", "account__publer_id")
