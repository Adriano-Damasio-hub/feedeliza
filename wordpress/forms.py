from __future__ import annotations

from django import forms
from django.apps import apps

from .models import WPPost, WPCategory


class WPPostForm(forms.ModelForm):
    # campo para criar categoria nova estilo WP (“Adicionar nova categoria”)
    new_category = forms.CharField(
        required=False,
        label="Adicionar nova categoria",
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Ex.: Notícias"}),
    )

    class Meta:
        model = WPPost
        fields = ["title", "content", "excerpt", "status", "categories", "featured_image", "featured_image_url"]
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-control", "placeholder": "Adicionar título"}),
            "content": forms.Textarea(attrs={"class": "form-control", "rows": 16, "placeholder": "Escreva seu post..."}),
            "excerpt": forms.Textarea(attrs={"class": "form-control", "rows": 4, "placeholder": "Resumo (opcional)"}),
            "status": forms.Select(attrs={"class": "form-select"}),
            "categories": forms.SelectMultiple(attrs={"class": "form-select", "size": 8}),
            "featured_image": forms.ClearableFileInput(attrs={"class": "form-control", "accept": "image/*"}),
            "featured_image_url": forms.URLInput(attrs={"class": "form-control", "placeholder": "https://... (opcional)"}),
        }

    def __init__(self, *args, **kwargs):
        self.cliente = kwargs.pop("cliente", None)
        super().__init__(*args, **kwargs)

        # filtra categorias por cliente
        if self.cliente is not None:
            self.fields["categories"].queryset = WPCategory.objects.filter(cliente=self.cliente).order_by("name")
        else:
            self.fields["categories"].queryset = WPCategory.objects.none()

    def save(self, commit=True):
        obj: WPPost = super().save(commit=False)

        # cria categoria nova se informado
        cat_name = (self.cleaned_data.get("new_category") or "").strip()
        if cat_name and self.cliente is not None:
            cat, _ = WPCategory.objects.get_or_create(cliente=self.cliente, name=cat_name, defaults={"slug": None})
            # adiciona no M2M após salvar (abaixo)
            self._new_cat_to_add = cat
        else:
            self._new_cat_to_add = None

        if commit:
            obj.save()
            self.save_m2m()
            if self._new_cat_to_add:
                obj.categories.add(self._new_cat_to_add)
        return obj

from carrossel.models import CarouselType


class WPPostToCarouselForm(forms.Form):
    tipo_id = forms.ModelChoiceField(
        queryset=CarouselType.objects.filter(ativo=True).order_by("id"),
        required=False,
        empty_label="(usar tipo padrão)",
        label="Tipo de carrossel",
    )
    texto = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"rows": 10}),
        label="Texto para gerar carrossel",
        help_text="Se vazio, usará o conteúdo do artigo.",
    )

class WPPostGlobalCreateForm(WPPostForm):
    """
    Criação global: o usuário escolhe o cliente (dentre os permitidos).
    Reaproveita WPPostForm para o restante e mantém o filtro de categorias por cliente.
    """
    cliente = forms.ModelChoiceField(
        queryset=None,
        required=True,
        label="Cliente",
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    def __init__(self, *args, **kwargs):
        cliente_queryset = kwargs.pop("cliente_queryset", None)
        super().__init__(*args, cliente=None, **kwargs)

        Cliente = apps.get_model("clientes", "Cliente")

        if cliente_queryset is None:
            cliente_queryset = Cliente.objects.none()

        self.fields["cliente"].queryset = cliente_queryset

        # Se o form estiver bound (POST) e já vier cliente selecionado,
        # ajusta o queryset de categorias para aquele cliente,
        # permitindo re-render sem perder a lista de categorias.
        data = getattr(self, "data", None) or {}
        raw_cliente_id = (data.get("cliente") or "").strip()
        if raw_cliente_id.isdigit():
            try:
                selected = cliente_queryset.filter(pk=int(raw_cliente_id)).first()
                if selected:
                    self.cliente = selected
                    self.fields["categories"].queryset = WPCategory.objects.filter(cliente=selected).order_by("name")
            except Exception:
                pass

    def save(self, commit=True):
        self.cliente = self.cleaned_data["cliente"]
        obj = super().save(commit=False)
        obj.cliente = self.cliente

        if commit:
            obj.save()
            self.save_m2m()
            if getattr(self, "_new_cat_to_add", None):
                obj.categories.add(self._new_cat_to_add)

        return obj
