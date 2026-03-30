from django import forms
from django.contrib.auth import get_user_model

from .models import Cliente, ClienteUser


class ClienteForm(forms.ModelForm):
    observacoes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 4}),
        label="Observações",
        help_text="Campo livre. Será salvo em meta[\"observacoes\"].",
    )

    class Meta:
        model = Cliente
        fields = [
            "nome",
            "slug",
            "kind",
            "documento",
            "email",
            "telefone",
            "publer_token",        # ✅ NOVO
            "wordpress_token",     # ✅ NOVO
            "ativo",
            "wordpress_site_url",
        ]
        widgets = {
            "nome": forms.TextInput(attrs={"class": "form-control"}),
            "slug": forms.TextInput(attrs={"class": "form-control", "placeholder": "opcional (auto)"}),
            "kind": forms.Select(attrs={"class": "form-select"}),
            "documento": forms.TextInput(attrs={"class": "form-control", "placeholder": "CPF/CNPJ (opcional)"}),
            "email": forms.EmailInput(attrs={"class": "form-control"}),
            "telefone": forms.TextInput(attrs={"class": "form-control"}),
            # ✅ NOVO
            "publer_token": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "wordpress_token": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "wordpress_site_url": forms.URLInput(attrs={
                "class": "form-control",
                "placeholder": "https://simetasc.com.br",
            }),
            "ativo": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Preenche "observacoes" a partir do JSON meta
        if self.instance and getattr(self.instance, "pk", None):
            meta = self.instance.meta or {}
            self.fields["observacoes"].initial = (meta.get("observacoes") or "").strip()

    def clean_slug(self):
        # slug realmente opcional
        return (self.cleaned_data.get("slug") or "").strip()

    def save(self, commit=True):
        obj: Cliente = super().save(commit=False)

        # Salva observações dentro do JSON meta
        obs = (self.cleaned_data.get("observacoes") or "").strip()
        meta = obj.meta or {}
        if obs:
            meta["observacoes"] = obs
        else:
            meta.pop("observacoes", None)
        obj.meta = meta

        if commit:
            obj.save()
        return obj


class ClienteUserAddForm(forms.Form):
    user = forms.ModelChoiceField(
        queryset=get_user_model().objects.none(),
        widget=forms.Select(attrs={"class": "form-select"}),
        label="Usuário",
    )
    role = forms.ChoiceField(
        choices=ClienteUser.ROLE_CHOICES,
        widget=forms.Select(attrs={"class": "form-select"}),
        label="Papel",
    )
    ativo = forms.BooleanField(
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
        label="Ativo",
    )

    def __init__(self, *args, cliente: Cliente, **kwargs):
        super().__init__(*args, **kwargs)
        User = get_user_model()
        already = cliente.memberships.values_list("user_id", flat=True)
        self.fields["user"].queryset = User.objects.exclude(id__in=list(already)).order_by("username")


class ClienteUserRoleForm(forms.Form):
    membership_id = forms.IntegerField(widget=forms.HiddenInput())
    role = forms.ChoiceField(
        choices=ClienteUser.ROLE_CHOICES,
        widget=forms.Select(attrs={"class": "form-select form-select-sm"}),
        label="Papel",
    )


class ClienteUserToggleActiveForm(forms.Form):
    membership_id = forms.IntegerField(widget=forms.HiddenInput())

from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm


UserModel = get_user_model()


class SiteUserCreateForm(UserCreationForm):
    """
    Cria usuário do site (AUTH_USER_MODEL), com senha.
    Funciona com o User padrão e com a maioria dos users customizados.
    """

    email = forms.EmailField(
        required=False,
        widget=forms.EmailInput(attrs={"class": "form-control"}),
        label="Email (opcional)",
    )
    first_name = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control"}),
        label="Nome (opcional)",
    )
    last_name = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control"}),
        label="Sobrenome (opcional)",
    )
    is_staff = forms.BooleanField(
        required=False,
        initial=False,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
        label="É staff/admin?",
        help_text="Marque apenas se este usuário também poderá administrar o site.",
    )
    is_active = forms.BooleanField(
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
        label="Ativo",
    )

    class Meta(UserCreationForm.Meta):
        model = UserModel
        # Inclui o USERNAME_FIELD (pode ser username ou email dependendo do seu projeto)
        fields = (UserModel.USERNAME_FIELD, "email", "first_name", "last_name")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Ajuste visual bootstrap nos campos do form base (inclui USERNAME_FIELD e passwords)
        username_field = UserModel.USERNAME_FIELD
        if username_field in self.fields:
            self.fields[username_field].widget.attrs.update({"class": "form-control"})

        # passwords do UserCreationForm
        self.fields["password1"].widget.attrs.update({"class": "form-control"})
        self.fields["password2"].widget.attrs.update({"class": "form-control"})

    def save(self, commit=True):
        user = super().save(commit=False)

        # Campos extras
        if "email" in self.cleaned_data:
            setattr(user, "email", self.cleaned_data.get("email") or "")
        if hasattr(user, "first_name"):
            user.first_name = self.cleaned_data.get("first_name") or ""
        if hasattr(user, "last_name"):
            user.last_name = self.cleaned_data.get("last_name") or ""
        if hasattr(user, "is_staff"):
            user.is_staff = bool(self.cleaned_data.get("is_staff", False))
        if hasattr(user, "is_active"):
            user.is_active = bool(self.cleaned_data.get("is_active", True))

        if commit:
            user.save()
        return user
