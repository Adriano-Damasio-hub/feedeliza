from django.contrib import admin
from .models import (
    Carousel,
    CarouselPage,
    PlacidSlot,
    PlacidImageAsset,
    CarouselPageSlotSelection,
)


class CarouselPageInline(admin.TabularInline):
    model = CarouselPage
    extra = 0


@admin.register(Carousel)
class CarouselAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "created_at", "total_paginas")
    inlines = [CarouselPageInline]


@admin.register(PlacidSlot)
class PlacidSlotAdmin(admin.ModelAdmin):
    list_display = ("id", "code", "label", "ativo")
    search_fields = ("code", "label")


@admin.register(PlacidImageAsset)
class PlacidImageAssetAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "slot", "ativo", "created_at")
    list_filter = ("slot", "ativo")
    search_fields = ("name",)


@admin.register(CarouselPageSlotSelection)
class CarouselPageSlotSelectionAdmin(admin.ModelAdmin):
    list_display = ("page", "slot", "asset")
    list_filter = ("slot",)
