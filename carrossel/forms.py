from __future__ import annotations

from django import forms
from django.apps import apps
from django.contrib.auth import get_user_model
from django.db.models import Q

from publer.constants import (
    PUBLER_PROVIDER_LABELS,
    PUBLER_SUPPORTED_CONTENT_TYPES,
)

from .models import (
    CarouselType,
    PlacidTemplate,
    CarouselTypeTemplate,
    PlacidTemplateSlot,
    PlacidSlot,
)

# Se você já tem isso no seu arquivo, mantenha; se não tiver, comente e deixe fallback
try:
    from publer.constants import PUBLER_PROVIDER_LABELS as _PUBLER_PROVIDER_LABELS
except Exception:
    _PUBLER_PROVIDER_LABELS = {}

# Se o import acima falhar, caímos no mapping default já importado no topo (se existir)
if isinstance(_PUBLER_PROVIDER_LABELS, dict) and _PUBLER_PROVIDER_LABELS:
    PUBLER_PROVIDER_LABELS = _PUBLER_PROVIDER_LABELS


class CarouselTypeForm(forms.ModelForm):
    class Meta:
        model = CarouselType
        fields = [
            "nome",

            # ✅ NOVO
            "kind",

            "n8n_webhook_url",
            "ativo",
            "cliente",

            # ✅ (recomendado) mantém editável o fallback legado
            "placid_template_capa",
            "placid_template_interno",

            # Publer
            "publer_account",
            "publer_provider",
            "publer_content_type",
        ]
        widgets = {
            "nome": forms.TextInput(attrs={"class": "form-control"}),
            "kind": forms.Select(attrs={"class": "form-select"}),  # ✅ NOVO

            "n8n_webhook_url": forms.URLInput(attrs={"class": "form-control"}),
            "ativo": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "cliente": forms.Select(attrs={"class": "form-select"}),

            # ✅ (recomendado) fallback legado
            "placid_template_capa": forms.TextInput(attrs={"class": "form-control"}),
            "placid_template_interno": forms.TextInput(attrs={"class": "form-control"}),

            # Publer
            "publer_account": forms.Select(attrs={"class": "form-select"}),
            "publer_provider": forms.Select(attrs={"class": "form-select"}),
            "publer_content_type": forms.Select(attrs={"class": "form-select"}),
        }

    def __init__(self, *args, request=None, **kwargs):
        self.request = request
        super().__init__(*args, **kwargs)

        # Exponho pro template JS (conta_id -> provider)
        self.publer_accounts_provider_map = {}
        self.has_publer_accounts = False

        # -------------------------
        # 0) GARANTE queryset de clientes no dropdown (staff vê TODOS)
        # -------------------------
        if "cliente" in self.fields:
            self.fields["cliente"].required = False
            try:
                ClienteModel = apps.get_model("clientes", "Cliente")
            except Exception:
                ClienteModel = None

            if (
                ClienteModel is not None
                and getattr(self.fields["cliente"].queryset, "model", None) == ClienteModel
            ):
                self.fields["cliente"].queryset = ClienteModel.objects.all().order_by("nome", "id")
                try:
                    self.fields["cliente"].empty_label = "— (global) —"
                except Exception:
                    pass

        # -------------------------
        # 1) Determina "cliente alvo" (POST > initial explícito > instance > request)
        # -------------------------
        cliente_ref = None
        cliente_override_requested = False

        raw_cliente_id = (self.data.get("cliente") or "").strip()
        if raw_cliente_id:
            cliente_override_requested = True
        if raw_cliente_id.isdigit() and "cliente" in self.fields:
            try:
                cliente_ref = self.fields["cliente"].queryset.filter(pk=int(raw_cliente_id)).first()
            except Exception:
                cliente_ref = None

        if cliente_ref is None and "cliente" in self.fields:
            ini = self.initial.get("cliente")
            if ini not in (None, ""):
                cliente_override_requested = True
                try:
                    if isinstance(ini, int) or (isinstance(ini, str) and str(ini).isdigit()):
                        cliente_ref = self.fields["cliente"].queryset.filter(pk=int(ini)).first()
                    else:
                        cliente_ref = ini
                except Exception:
                    pass

        if cliente_ref is None and getattr(self.instance, "pk", None):
            try:
                cliente_ref = getattr(self.instance, "cliente", None)
            except Exception:
                cliente_ref = None

        if cliente_ref is None and self.request is not None:
            if not getattr(self.request.user, "is_staff", False):
                cliente_ref = self.request.user  # cai na resolução abaixo

        # -------------------------
        # 2) Resolve para clientes.Cliente (de forma tolerante)
        # -------------------------
        cliente_obj = self._resolve_cliente_model_instance(cliente_ref)

        # -------------------------
        # 3) Se existir publer_account no model, lista contas do cliente
        # -------------------------
        if "publer_account" in self.fields:
            accounts_qs = self._get_linked_accounts_for_cliente(cliente_obj)

            # garante que em edição a conta atual apareça (mesmo se o filtro mudar)
            try:
                current_id = getattr(self.instance, "publer_account_id", None)
                instance_cliente_id = getattr(self.instance, "cliente_id", None)
                selected_cliente_id = getattr(cliente_obj, "id", None)
                should_keep_current = not cliente_override_requested
                if (
                    instance_cliente_id
                    and selected_cliente_id
                    and instance_cliente_id == selected_cliente_id
                ):
                    should_keep_current = True
                if current_id and accounts_qs is not None and should_keep_current:
                    accounts_qs = accounts_qs | accounts_qs.model.objects.filter(pk=current_id)
            except Exception:
                pass

            if accounts_qs is not None:
                self.fields["publer_account"].queryset = accounts_qs
            else:
                self.fields["publer_account"].queryset = self.fields["publer_account"].queryset.none()

            self.fields["publer_account"].required = False

            # monta conta_id -> provider p/ JS
            prov_map = {}
            try:
                for acc in self.fields["publer_account"].queryset:
                    prov = self._get_provider_from_account(acc)
                    if prov:
                        prov_map[str(acc.pk)] = prov
            except Exception:
                prov_map = {}

            self.publer_accounts_provider_map = prov_map
            self.has_publer_accounts = bool(prov_map)

        # -------------------------
        # 4) Provider choices (fallback)
        #    - se houver contas, restringe a providers presentes nelas
        #    - se não houver, usa o mapping global
        # -------------------------
        allowed_providers = []
        if self.has_publer_accounts:
            allowed_providers = sorted(set(self.publer_accounts_provider_map.values()))
        else:
            allowed_providers = self._get_linked_providers_for_cliente(cliente_obj)

        if not allowed_providers:
            allowed_providers = sorted(PUBLER_SUPPORTED_CONTENT_TYPES.keys())

        provider_choices = [("", "— selecione —")]
        for code in allowed_providers:
            label = PUBLER_PROVIDER_LABELS.get(code, code.replace("_", " ").title())
            provider_choices.append((code, label))

        if "publer_provider" in self.fields:
            self.fields["publer_provider"].choices = provider_choices

        # -------------------------
        # 5) Content types conforme provider efetivo
        #    - se houver conta selecionada, provider vem dela
        #    - senão, provider vem do select
        # -------------------------
        selected_provider = (
            (self.data.get("publer_provider") or "").strip()
            or (getattr(self.instance, "publer_provider", "") or "").strip()
        )

        # se conta selecionada no POST, sobrepõe provider
        if "publer_account" in self.fields:
            acc_id = (self.data.get("publer_account") or "").strip()
            if acc_id and acc_id in self.publer_accounts_provider_map:
                selected_provider = self.publer_accounts_provider_map.get(acc_id) or selected_provider

        ct_choices = [("", "— selecione —")]
        if selected_provider in PUBLER_SUPPORTED_CONTENT_TYPES:
            for ct in PUBLER_SUPPORTED_CONTENT_TYPES[selected_provider]:
                ct_choices.append((ct, ct))

        if "publer_content_type" in self.fields:
            self.fields["publer_content_type"].choices = ct_choices

    # -------------------------
    # Helpers (tolerantes)
    # -------------------------
    def _resolve_cliente_model_instance(self, cliente_ref):
        if not cliente_ref:
            return None
        try:
            ClienteModel = apps.get_model("clientes", "Cliente")
        except Exception:
            return None

        # já é Cliente
        if isinstance(cliente_ref, ClienteModel):
            return cliente_ref

        # veio como id
        if isinstance(cliente_ref, int) or (isinstance(cliente_ref, str) and str(cliente_ref).isdigit()):
            try:
                return ClienteModel.objects.filter(pk=int(cliente_ref)).first()
            except Exception:
                return None

        UserModel = get_user_model()
        if isinstance(cliente_ref, UserModel):
            # tenta relações no ClienteModel apontando pro User
            for f in ClienteModel._meta.get_fields():
                if getattr(f, "is_relation", False) and not getattr(f, "auto_created", False):
                    if getattr(f, "related_model", None) == UserModel:
                        try:
                            obj = ClienteModel.objects.filter(**{f.name: cliente_ref}).first()
                            if obj:
                                return obj
                        except Exception:
                            pass

            for f in ClienteModel._meta.get_fields():
                if getattr(f, "many_to_many", False) and not getattr(f, "auto_created", False):
                    if getattr(f, "related_model", None) == UserModel:
                        try:
                            obj = ClienteModel.objects.filter(**{f.name: cliente_ref}).first()
                            if obj:
                                return obj
                        except Exception:
                            pass

        return None

    def _has_field(self, Model, field_name: str) -> bool:
        try:
            Model._meta.get_field(field_name)
            return True
        except Exception:
            return False

    def _get_provider_from_account(self, acc) -> str:
        for attr in ("provider", "network", "platform", "social_provider"):
            try:
                v = getattr(acc, attr, None)
                if isinstance(v, str) and v.strip():
                    p = v.strip().lower()
                    if p in ("x", "twitter_x"):
                        p = "twitter"
                    return p
            except Exception:
                pass
        return ""

    def _get_linked_accounts_for_cliente(self, cliente_obj):
        """
        Retorna queryset de contas do Publer vinculadas ao cliente, tolerando variações de schema.
        Prioridade:
        1) ClientePublerAccount filtrando direto por cliente
        2) ClientePublerAccount via config (ClientePublerConfig)
        3) PublerAccount via workspace do config
        """
        if not cliente_obj:
            return None

        try:
            ClientePublerConfig = apps.get_model("publer", "ClientePublerConfig")
            ClientePublerAccount = apps.get_model("publer", "ClientePublerAccount")
            PublerAccount = apps.get_model("publer", "PublerAccount")
        except Exception:
            return None

        # 1) ClientePublerAccount tem FK cliente?
        if self._has_field(ClientePublerAccount, "cliente_id"):
            try:
                return ClientePublerAccount.objects.filter(cliente_id=cliente_obj.id).order_by("id")
            except Exception:
                pass
        if self._has_field(ClientePublerAccount, "cliente"):
            try:
                return ClientePublerAccount.objects.filter(cliente=cliente_obj).order_by("id")
            except Exception:
                pass

        # encontra config do cliente (nome de FK pode variar)
        config = None
        for fk in ("cliente", "cliente_id"):
            if self._has_field(ClientePublerConfig, fk):
                try:
                    if fk.endswith("_id"):
                        config = (
                            ClientePublerConfig.objects
                            .filter(**{fk: cliente_obj.id})
                            .select_related("workspace")
                            .first()
                        )
                    else:
                        config = (
                            ClientePublerConfig.objects
                            .filter(**{fk: cliente_obj})
                            .select_related("workspace")
                            .first()
                        )
                    if config:
                        break
                except Exception:
                    continue

        if not config:
            return ClientePublerAccount.objects.none()

        # respeita enabled se existir
        try:
            if self._has_field(ClientePublerConfig, "enabled") and not getattr(config, "enabled", True):
                return ClientePublerAccount.objects.none()
        except Exception:
            pass

        # 2) ClientePublerAccount tem FK config?
        for fk in ("config", "cliente_config", "publer_config"):
            if self._has_field(ClientePublerAccount, fk):
                try:
                    return ClientePublerAccount.objects.filter(**{fk: config}).order_by("id")
                except Exception:
                    pass

        # 3) fallback: PublerAccount por workspace do config
        ws_id = getattr(config, "workspace_id", None) or getattr(getattr(config, "workspace", None), "id", None)
        if ws_id and self._has_field(PublerAccount, "workspace_id"):
            try:
                return PublerAccount.objects.filter(workspace_id=ws_id).order_by("id")
            except Exception:
                pass
        if ws_id and self._has_field(PublerAccount, "workspace"):
            try:
                return PublerAccount.objects.filter(workspace_id=ws_id).order_by("id")
            except Exception:
                pass

        return ClientePublerAccount.objects.none()

    def _get_linked_providers_for_cliente(self, cliente_obj):
        """
        Mantém seu fallback antigo (providers), mas agora com cliente já resolvido.
        """
        if not cliente_obj:
            return []

        try:
            ClientePublerConfig = apps.get_model("publer", "ClientePublerConfig")
            ClientePublerAccount = apps.get_model("publer", "ClientePublerAccount")
            PublerAccount = apps.get_model("publer", "PublerAccount")
        except Exception:
            return []

        config = None
        for fk in ("cliente", "cliente_id"):
            if self._has_field(ClientePublerConfig, fk):
                try:
                    config = (
                        ClientePublerConfig.objects
                        .filter(**{fk: (cliente_obj.id if fk.endswith("_id") else cliente_obj)})
                        .select_related("workspace")
                        .first()
                    )
                    if config:
                        break
                except Exception:
                    continue

        if not config:
            return []

        try:
            if self._has_field(ClientePublerConfig, "enabled") and not getattr(config, "enabled", True):
                return []
        except Exception:
            pass

        def _norm_provider(p: str) -> str:
            p = (p or "").strip().lower()
            if p in ("x", "twitter_x"):
                return "twitter"
            return p

        providers = []
        # tenta ClientePublerAccount por config
        for fk in ("config", "cliente_config", "publer_config"):
            if self._has_field(ClientePublerAccount, fk):
                try:
                    providers = list(
                        ClientePublerAccount.objects
                        .filter(**{fk: config})
                        .values_list("provider", flat=True)
                        .distinct()
                    )
                    break
                except Exception:
                    continue

        providers = [_norm_provider(p) for p in providers if p]
        providers = [p for p in providers if p in PUBLER_SUPPORTED_CONTENT_TYPES]
        if providers:
            return sorted(set(providers))

        ws_id = getattr(config, "workspace_id", None) or getattr(getattr(config, "workspace", None), "id", None)
        if ws_id:
            try:
                ws_providers = list(
                    PublerAccount.objects
                    .filter(workspace_id=ws_id)
                    .values_list("provider", flat=True)
                    .distinct()
                )
                ws_providers = [_norm_provider(p) for p in ws_providers if p]
                ws_providers = [p for p in ws_providers if p in PUBLER_SUPPORTED_CONTENT_TYPES]
                if ws_providers:
                    return sorted(set(ws_providers))
            except Exception:
                pass

        return []

    # -------------------------
    # Clean: garante coerência account -> provider -> content_type
    # -------------------------
    def clean(self):
        cleaned = super().clean()

        cliente_obj = cleaned.get("cliente", None)
        account = cleaned.get("publer_account", None)
        provider = (cleaned.get("publer_provider") or "").strip()
        content_type = (cleaned.get("publer_content_type") or "").strip()

        if account is not None and cliente_obj is not None:
            expected_accounts = self._get_linked_accounts_for_cliente(cliente_obj)
            if expected_accounts is not None:
                account_pk = getattr(account, "pk", None)
                if account_pk is None or not expected_accounts.filter(pk=account_pk).exists():
                    self.add_error("publer_account", "A conta Publer selecionada não pertence ao cliente informado.")
                    return cleaned

        # se escolheu conta, provider vira automático
        if account is not None:
            acc_provider = self._get_provider_from_account(account)
            if acc_provider:
                cleaned["publer_provider"] = acc_provider
                provider = acc_provider

        if not provider and not content_type:
            return cleaned

        if provider and not content_type:
            raise forms.ValidationError(
                "Selecione o formato do post (content type) para a conta/rede escolhida."
            )

        if content_type and not provider:
            raise forms.ValidationError(
                "Selecione a conta/rede social antes do formato do post."
            )

        allowed = PUBLER_SUPPORTED_CONTENT_TYPES.get(provider) or []
        if content_type not in allowed:
            raise forms.ValidationError(
                f"Formato inválido para '{provider}'. Formatos aceitos: {', '.join(allowed) if allowed else '(nenhum)'}."
            )

        return cleaned

    def clean_nome(self):
        nome = (self.cleaned_data.get("nome") or "").strip()
        if not nome:
            raise forms.ValidationError("Informe um nome para o tipo.")
        return nome


class PlacidTemplateForm(forms.ModelForm):
    class Meta:
        model = PlacidTemplate
        fields = ["nome", "label", "uuid", "ativo"]
        widgets = {
            "nome": forms.TextInput(attrs={"class": "form-control"}),
            "label": forms.TextInput(attrs={"class": "form-control"}),
            "uuid": forms.TextInput(attrs={"class": "form-control"}),
            "ativo": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def clean_uuid(self):
        uuid = (self.cleaned_data.get("uuid") or "").strip()
        if not uuid:
            raise forms.ValidationError("Informe o UUID do template no Placid.")
        return uuid

    def clean_nome(self):
        nome = (self.cleaned_data.get("nome") or "").strip()
        if not nome:
            raise forms.ValidationError("Informe um nome para o template.")
        return nome

    def clean_label(self):
        return (self.cleaned_data.get("label") or "").strip()


class CarouselTypeTemplateForm(forms.ModelForm):
    class Meta:
        model = CarouselTypeTemplate
        fields = ["role", "template", "ordem", "ativo"]
        widgets = {
            "role": forms.Select(attrs={"class": "form-select"}),
            "template": forms.Select(attrs={"class": "form-select"}),
            "ordem": forms.NumberInput(attrs={"class": "form-control", "min": 1}),
            "ativo": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        cliente = kwargs.pop("cliente", None)  # ✅ NOVO (opcional)
        super().__init__(*args, **kwargs)

        qs = PlacidTemplate.objects.filter(ativo=True)

        # cliente=None => só globais
        # cliente definido => globais + do cliente
        if cliente:
            qs = qs.filter(Q(cliente__isnull=True) | Q(cliente=cliente))
        else:
            qs = qs.filter(cliente__isnull=True)

        self.fields["template"].queryset = qs.order_by("nome", "id")


class PlacidTemplateSlotForm(forms.ModelForm):
    class Meta:
        model = PlacidTemplateSlot
        fields = ["slot", "required"]
        widgets = {
            "slot": forms.Select(attrs={"class": "form-select"}),
            "required": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["slot"].queryset = PlacidSlot.objects.filter(ativo=True).order_by("label", "id")
