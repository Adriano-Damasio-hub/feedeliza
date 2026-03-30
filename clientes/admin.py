from django import forms
from django.contrib import admin

from .models import Cliente, ClienteApiCredential, ClienteUser


class ClienteApiCredentialInlineForm(forms.ModelForm):
    class Meta:
        model = ClienteApiCredential
        fields = "__all__"
        widgets = {
            "token": forms.PasswordInput(render_value=True),
        }


class ClienteUserInline(admin.TabularInline):
    model = ClienteUser
    extra = 1
    autocomplete_fields = ("user",)
    fields = ("user", "role", "ativo", "created_at")
    readonly_fields = ("created_at",)


class ClienteApiCredentialInline(admin.TabularInline):
    model = ClienteApiCredential
    form = ClienteApiCredentialInlineForm
    extra = 0
    fields = ("provider", "label", "token", "ativo", "created_at", "updated_at")
    readonly_fields = ("created_at", "updated_at")


@admin.register(Cliente)
class ClienteAdmin(admin.ModelAdmin):
    list_display = ("nome", "kind", "documento", "ativo", "slug", "created_at")
    list_filter = ("ativo", "kind")
    search_fields = ("nome", "slug", "documento", "email", "telefone")
    prepopulated_fields = {"slug": ("nome",)}
    inlines = (ClienteUserInline, ClienteApiCredentialInline)
    readonly_fields = ("created_at", "updated_at")


@admin.register(ClienteUser)
class ClienteUserAdmin(admin.ModelAdmin):
    list_display = ("cliente", "user", "role", "ativo", "created_at")
    list_filter = ("role", "ativo")
    search_fields = ("cliente__nome", "user__username", "user__email")
    autocomplete_fields = ("cliente", "user")
    readonly_fields = ("created_at",)


@admin.register(ClienteApiCredential)
class ClienteApiCredentialAdmin(admin.ModelAdmin):
    list_display = ("cliente", "provider", "label", "ativo", "updated_at")
    list_filter = ("provider", "ativo")
    search_fields = ("cliente__nome", "label")
    autocomplete_fields = ("cliente",)
    readonly_fields = ("created_at", "updated_at")
    form = ClienteApiCredentialInlineForm

