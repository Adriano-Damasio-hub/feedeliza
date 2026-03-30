from __future__ import annotations

from django.contrib.auth import get_user_model
from django.contrib.sessions.middleware import SessionMiddleware
from django.test import RequestFactory, TestCase

from clientes.models import Cliente
from publer.models import (
    ClientePublerAccount,
    ClientePublerConfig,
    PublerAccount,
    PublerWorkspace,
)

from .helpers import _get_placid_images_for_carousel
from .forms import CarouselTypeForm
from .models import Carousel, CarouselPage, CarouselType


class CarouselTypeFormClientePublerTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.user = self._create_staff_user()

    def _create_staff_user(self):
        User = get_user_model()
        username_field = User.USERNAME_FIELD
        user_kwargs = {username_field: "staff_carrossel_teste"}
        if username_field != "email":
            user_kwargs["email"] = "staff_carrossel_teste@example.com"
        user = User.objects.create_user(password="SenhaTeste#123", **user_kwargs)
        user.is_staff = True
        user.save(update_fields=["is_staff"])
        return user

    def _request(self, method: str = "get"):
        req = self.factory.post("/tipos/editar/") if method == "post" else self.factory.get("/tipos/editar/")
        req.user = self.user
        return req

    def _create_link(self, *, cliente: Cliente, ws_publer_id: str, account_publer_id: str, provider: str):
        ws = PublerWorkspace.objects.create(publer_id=ws_publer_id, name=f"Workspace {ws_publer_id}")
        account = PublerAccount.objects.create(
            workspace=ws,
            publer_id=account_publer_id,
            provider=provider,
            name=f"Conta {account_publer_id}",
        )
        config = ClientePublerConfig.objects.create(cliente=cliente, workspace=ws)
        return ClientePublerAccount.objects.create(
            config=config,
            provider=provider,
            account=account,
            is_default=True,
        )

    def test_edit_with_cliente_override_refilters_publer_accounts(self):
        cliente_a = Cliente.objects.create(nome="Cliente A")
        cliente_b = Cliente.objects.create(nome="Cliente B")
        link_a = self._create_link(
            cliente=cliente_a,
            ws_publer_id="ws-a",
            account_publer_id="acc-a",
            provider="instagram",
        )
        link_b = self._create_link(
            cliente=cliente_b,
            ws_publer_id="ws-b",
            account_publer_id="acc-b",
            provider="instagram",
        )

        tipo = CarouselType.objects.create(
            nome="Tipo cliente A",
            kind=CarouselType.KIND_CARROSSEL,
            placid_template_capa="tpl-capa-a",
            placid_template_interno="tpl-int-a",
            cliente=cliente_a,
            publer_account=link_a,
            publer_provider="instagram",
            publer_content_type="carousel",
        )

        form = CarouselTypeForm(
            instance=tipo,
            initial={"cliente": cliente_b.id},
            request=self._request("get"),
        )
        qs_ids = set(form.fields["publer_account"].queryset.values_list("id", flat=True))
        self.assertIn(link_b.id, qs_ids)
        self.assertNotIn(link_a.id, qs_ids)

    def test_rejects_publer_account_from_other_cliente_on_post(self):
        cliente_a = Cliente.objects.create(nome="Cliente A 2")
        cliente_b = Cliente.objects.create(nome="Cliente B 2")
        link_a = self._create_link(
            cliente=cliente_a,
            ws_publer_id="ws-a2",
            account_publer_id="acc-a2",
            provider="instagram",
        )
        link_b = self._create_link(
            cliente=cliente_b,
            ws_publer_id="ws-b2",
            account_publer_id="acc-b2",
            provider="instagram",
        )

        tipo = CarouselType.objects.create(
            nome="Tipo cliente A 2",
            kind=CarouselType.KIND_CARROSSEL,
            placid_template_capa="tpl-capa-a2",
            placid_template_interno="tpl-int-a2",
            cliente=cliente_a,
            publer_account=link_a,
            publer_provider="instagram",
            publer_content_type="carousel",
        )

        form = CarouselTypeForm(
            data={
                "nome": tipo.nome,
                "kind": tipo.kind,
                "n8n_webhook_url": "",
                "ativo": "on",
                "cliente": str(cliente_b.id),
                "placid_template_capa": tipo.placid_template_capa,
                "placid_template_interno": tipo.placid_template_interno,
                "publer_account": str(link_a.id),  # conta do cliente A
                "publer_provider": "instagram",
                "publer_content_type": "carousel",
            },
            instance=tipo,
            request=self._request("post"),
        )

        self.assertFalse(form.is_valid())
        self.assertIn("publer_account", form.errors)
        self.assertIn(link_b.id, set(form.fields["publer_account"].queryset.values_list("id", flat=True)))

    def test_edit_without_cliente_override_keeps_current_publer_account(self):
        cliente = Cliente.objects.create(nome="Cliente Único")
        link = self._create_link(
            cliente=cliente,
            ws_publer_id="ws-one",
            account_publer_id="acc-one",
            provider="instagram",
        )
        tipo = CarouselType.objects.create(
            nome="Tipo cliente único",
            kind=CarouselType.KIND_CARROSSEL,
            placid_template_capa="tpl-capa-1",
            placid_template_interno="tpl-int-1",
            cliente=cliente,
            publer_account=link,
            publer_provider="instagram",
            publer_content_type="carousel",
        )

        form = CarouselTypeForm(instance=tipo, request=self._request("get"))
        qs_ids = set(form.fields["publer_account"].queryset.values_list("id", flat=True))
        self.assertIn(link.id, qs_ids)


class PlacidImagesCompatTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.carousel = Carousel.objects.create(
            original_text="Texto base",
            total_paginas=1,
            raw_json={},
        )
        self.page = CarouselPage.objects.create(
            carousel=self.carousel,
            index=0,
            pagina_label="Capa",
            titulo="Capa",
        )

    def _request_with_session(self):
        request = self.factory.get("/preview/")
        middleware = SessionMiddleware(lambda req: None)
        middleware.process_request(request)
        request.session.save()
        return request

    def test_legacy_session_images_are_loaded_and_migrated_to_raw_json(self):
        request = self._request_with_session()
        request.session["placid_images_by_carousel"] = {
            str(self.carousel.id): {
                str(self.page.id): {
                    "image_url": "https://example.com/capa.png",
                    "status": "finished",
                }
            }
        }
        request.session.save()

        images = _get_placid_images_for_carousel(request, self.carousel.id)

        self.assertEqual(len(images), 1)
        self.assertEqual(images[0]["indice"], 0)
        self.assertEqual(images[0]["image_url"], "https://example.com/capa.png")

        self.carousel.refresh_from_db()
        self.assertIn("_placid_images", self.carousel.raw_json)
        self.assertEqual(
            self.carousel.raw_json["_placid_images"][0]["image_url"],
            "https://example.com/capa.png",
        )
