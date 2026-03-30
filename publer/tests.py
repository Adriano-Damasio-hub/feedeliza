from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from clientes.models import Cliente
from publer.models import (
    ClientePublerAccount,
    ClientePublerConfig,
    PublerAccount,
    PublerWorkspace,
)


class ClientePublerConfigViewTests(TestCase):
    def setUp(self):
        self.user = self._create_staff_user()
        self.client.force_login(self.user)
        self.cliente = Cliente.objects.create(nome="Cliente Teste")
        self.url = reverse("publer:cliente_config", args=[self.cliente.id])

    def _create_staff_user(self):
        User = get_user_model()
        username_field = User.USERNAME_FIELD
        user_kwargs = {username_field: "staff_teste"}
        if username_field != "email":
            user_kwargs["email"] = "staff_teste@example.com"
        user = User.objects.create_user(password="SenhaTeste#123", **user_kwargs)
        user.is_staff = True
        user.save(update_fields=["is_staff"])
        return user

    def test_switching_workspace_clears_old_links(self):
        ws_old = PublerWorkspace.objects.create(publer_id="ws-old", name="Workspace Antigo")
        ws_new = PublerWorkspace.objects.create(publer_id="ws-new", name="Workspace Novo")
        account_old = PublerAccount.objects.create(
            workspace=ws_old,
            publer_id="acc-old",
            provider="instagram",
            name="Conta Antiga",
        )
        config = ClientePublerConfig.objects.create(cliente=self.cliente, workspace=ws_old)
        ClientePublerAccount.objects.create(
            config=config,
            provider="instagram",
            account=account_old,
            is_default=True,
        )

        resp = self.client.post(
            self.url,
            data={"action": "save_workspace", "workspace_publer_id": ws_new.publer_id},
        )
        self.assertEqual(resp.status_code, 200)

        config.refresh_from_db()
        self.assertEqual(config.workspace_id, ws_new.id)
        self.assertFalse(ClientePublerAccount.objects.filter(config=config).exists())

    def test_link_account_rejects_mismatched_provider(self):
        ws = PublerWorkspace.objects.create(publer_id="ws-1", name="Workspace")
        account = PublerAccount.objects.create(
            workspace=ws,
            publer_id="acc-fb",
            provider="facebook",
            name="Conta FB",
        )
        config = ClientePublerConfig.objects.create(cliente=self.cliente, workspace=ws)

        resp = self.client.post(
            self.url,
            data={"action": "link_account", "provider": "instagram", "account_id": str(account.id)},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(
            ClientePublerAccount.objects.filter(
                config=config,
                provider="instagram",
                account=account,
            ).exists()
        )

    def test_link_account_rejects_provider_too_long(self):
        ws = PublerWorkspace.objects.create(publer_id="ws-2", name="Workspace")
        account = PublerAccount.objects.create(
            workspace=ws,
            publer_id="acc-ig",
            provider="instagram",
            name="Conta IG",
        )
        config = ClientePublerConfig.objects.create(cliente=self.cliente, workspace=ws)
        too_long_provider = "x" * 120

        resp = self.client.post(
            self.url,
            data={"action": "link_account", "provider": too_long_provider, "account_id": str(account.id)},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(ClientePublerAccount.objects.filter(config=config).exists())
