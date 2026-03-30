from __future__ import annotations

from django import forms

from .models import PublerWorkspace, PublerAccount, ClientePublerAccount


class WorkspaceSelectForm(forms.Form):
    workspace = forms.ModelChoiceField(
        queryset=PublerWorkspace.objects.all().order_by("name", "publer_id"),
        required=True,
        label="Workspace Publer",
        help_text="Selecione o workspace que representa este cliente.",
    )


class AccountLinkForm(forms.Form):
    provider = forms.ChoiceField(
        choices=ClientePublerAccount.PROVIDER_CHOICES,
        required=True,
        label="Rede",
    )
    account = forms.ModelChoiceField(
        queryset=PublerAccount.objects.none(),
        required=True,
        label="Conta",
        help_text="Lista filtrada pelo workspace (e opcionalmente pela rede).",
    )

    def __init__(self, *args, workspace: PublerWorkspace | None = None, provider_filter: str | None = None, **kwargs):
        super().__init__(*args, **kwargs)

        qs = PublerAccount.objects.none()
        if workspace is not None:
            qs = PublerAccount.objects.filter(workspace=workspace).order_by("provider", "name", "publer_id")
            if provider_filter:
                qs = qs.filter(provider=provider_filter)

        self.fields["account"].queryset = qs
