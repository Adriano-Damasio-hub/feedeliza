from django.contrib import admin
from .models import WPPost, WPCategory


@admin.register(WPCategory)
class WPCategoryAdmin(admin.ModelAdmin):
    list_display = ("id", "cliente", "name", "wp_id", "slug", "created_at")
    search_fields = ("name", "slug")
    list_filter = ("cliente",)


@admin.register(WPPost)
class WPPostAdmin(admin.ModelAdmin):
    list_display = ("id", "cliente", "title", "status", "wp_post_id", "updated_at")
    search_fields = ("title", "content")
    list_filter = ("cliente", "status")
    filter_horizontal = ("categories",)
