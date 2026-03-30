from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from clientes.models import Cliente

from .models import WPPost


class WPPostPublishFlowTests(TestCase):
    def setUp(self):
        self.user = self._create_staff_user()
        self.client.force_login(self.user)
        self.cliente = Cliente.objects.create(nome="Cliente WP Teste")
        self.post = WPPost.objects.create(
            cliente=self.cliente,
            title="Titulo original",
            content="<p>Conteudo original</p>",
            excerpt="Resumo original",
            status="draft",
        )

    def _create_staff_user(self):
        User = get_user_model()
        username_field = User.USERNAME_FIELD
        user_kwargs = {username_field: "staff_wp_teste"}
        if username_field != "email":
            user_kwargs["email"] = "staff_wp_teste@example.com"
        user = User.objects.create_user(password="SenhaTeste#123", **user_kwargs)
        user.is_staff = True
        user.save(update_fields=["is_staff"])
        return user

    @patch("wordpress.views.publicar_wp_post")
    def test_publish_from_edit_form_persists_form_changes_before_push(self, mock_publish):
        mock_publish.return_value = SimpleNamespace(ok=True, error=None)

        response = self.client.post(
            reverse("wordpress:post_publish", args=[self.post.id]),
            data={
                "title": "Titulo atualizado",
                "content": "<p>Conteudo atualizado</p>",
                "excerpt": "Resumo atualizado",
                "status": "draft",
                "featured_image_url": "https://example.com/capa.jpg",
                "new_category": "",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.post.refresh_from_db()

        self.assertEqual(self.post.title, "Titulo atualizado")
        self.assertEqual(self.post.content, "<p>Conteudo atualizado</p>")
        self.assertEqual(self.post.excerpt, "Resumo atualizado")
        self.assertEqual(self.post.featured_image_url, "https://example.com/capa.jpg")
        self.assertEqual(self.post.status, "publish")
        self.assertEqual(mock_publish.call_count, 1)
        pushed_post = mock_publish.call_args.args[0]
        self.assertEqual(pushed_post.title, "Titulo atualizado")
        self.assertEqual(pushed_post.status, "publish")

    @patch("wordpress.views.publicar_wp_post")
    def test_publish_from_list_keeps_existing_data_when_form_payload_is_absent(self, mock_publish):
        mock_publish.return_value = SimpleNamespace(ok=True, error=None)

        response = self.client.post(
            reverse("wordpress:post_publish", args=[self.post.id]),
            data={},
        )

        self.assertEqual(response.status_code, 302)
        self.post.refresh_from_db()

        self.assertEqual(self.post.title, "Titulo original")
        self.assertEqual(self.post.content, "<p>Conteudo original</p>")
        self.assertEqual(self.post.status, "publish")
        self.assertEqual(mock_publish.call_count, 1)
