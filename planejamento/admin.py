from django.contrib import admin
from .models import PlanningItem


@admin.register(PlanningItem)
class PlanningItemAdmin(admin.ModelAdmin):
    list_display = ("id", "kind", "cliente", "planned_date", "planned_time", "updated_at")
    list_filter = ("kind", "cliente")
    search_fields = ("object_id", "cliente__nome")
