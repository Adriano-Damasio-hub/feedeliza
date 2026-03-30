from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils.text import slugify


class Cliente(models.Model):
    KIND_EMPRESA = "empresa"
    KIND_PESSOA = "pessoa"
    KIND_MISTO = "misto"

    KIND_CHOICES = (
        (KIND_EMPRESA, "Empresa"),
        (KIND_PESSOA, "Pessoa"),
        (KIND_MISTO, "Misto / Não definido"),
    )

    nome = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True, db_index=True, blank=True)

    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default=KIND_MISTO)

    # CPF/CNPJ opcional (com máscara ou só números)
    documento = models.CharField(max_length=18, blank=True, default="")

    email = models.EmailField(blank=True, default="")
    telefone = models.CharField(max_length=30, blank=True, default="")

    # ✅ NOVO: tokens legíveis (não criptografados)
    publer_token = models.TextField(blank=True, default="")
    wordpress_token = models.TextField(blank=True, default="")

    wordpress_site_url = models.URLField( 
        "Endereço do site WordPress",
        blank=True,
        null=True,
        help_text="Ex.: https://simetasc.com.br (sem /wp-admin)"
    )

    ativo = models.BooleanField(default=True)

    # Campo livre para dados reutilizáveis no futuro (endereço, tags etc.)
    meta = models.JSONField(blank=True, default=dict)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("nome",)
        verbose_name = "Cliente"
        verbose_name_plural = "Clientes"

    def __str__(self) -> str:
        return self.nome

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = self._generate_unique_slug(self.nome)
        super().save(*args, **kwargs)

    @classmethod
    def _generate_unique_slug(cls, base: str) -> str:
        base_slug = slugify(base)[:200] or "cliente"
        slug = base_slug
        i = 2
        while cls.objects.filter(slug=slug).exists():
            slug = f"{base_slug}-{i}"
            i += 1
        return slug


class ClienteUser(models.Model):
    ROLE_OWNER = "owner"
    ROLE_EDITOR = "editor"
    ROLE_VIEWER = "viewer"

    ROLE_CHOICES = (
        (ROLE_OWNER, "Owner (admin do cliente)"),
        (ROLE_EDITOR, "Editor"),
        (ROLE_VIEWER, "Viewer (somente leitura)"),
    )

    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="cliente_memberships")

    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=ROLE_EDITOR)
    ativo = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = (("cliente", "user"),)
        indexes = [
            models.Index(fields=["user", "ativo"]),
            models.Index(fields=["cliente", "ativo"]),
        ]
        verbose_name = "Vínculo de Usuário ao Cliente"
        verbose_name_plural = "Vínculos de Usuário ao Cliente"

    def __str__(self) -> str:
        return f"{self.cliente} ← {self.user} ({self.role})"

    @classmethod
    def active_cliente_ids_for_user(cls, user) -> set[int]:
        if not user or not getattr(user, "is_authenticated", False):
            return set()
        return set(
            cls.objects.filter(user=user, ativo=True, cliente__ativo=True)
            .values_list("cliente_id", flat=True)
        )

    @classmethod
    def user_has_cliente(cls, user, cliente_id: int) -> bool:
        if not user or not getattr(user, "is_authenticated", False) or not cliente_id:
            return False
        return cls.objects.filter(user=user, cliente_id=cliente_id, ativo=True, cliente__ativo=True).exists()

    @classmethod
    def user_can_edit_cliente(cls, user, cliente_id: int) -> bool:
        if not user or not getattr(user, "is_authenticated", False) or not cliente_id:
            return False
        return cls.objects.filter(
            user=user,
            cliente_id=cliente_id,
            ativo=True,
            cliente__ativo=True,
            role__in=[cls.ROLE_OWNER, cls.ROLE_EDITOR],
        ).exists()


class ClienteApiCredential(models.Model):
    PROVIDER_PLACID = "placid"
    PROVIDER_PUBLER = "publer"

    PROVIDER_CHOICES = (
        (PROVIDER_PLACID, "Placid"),
        (PROVIDER_PUBLER, "Publer"),
    )

    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name="api_credentials")
    provider = models.CharField(max_length=20, choices=PROVIDER_CHOICES)
    label = models.CharField(max_length=80, blank=True, default="")

    # Token/API key (guardado no banco). Em produção o ideal é criptografar.
    token = models.CharField(max_length=255)

    ativo = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["cliente", "provider", "ativo"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["cliente", "provider"],
                condition=Q(ativo=True),
                name="uniq_active_credential_per_provider_per_cliente",
            )
        ]
        verbose_name = "Credencial de API do Cliente"
        verbose_name_plural = "Credenciais de API do Cliente"

    def __str__(self) -> str:
        label = f" ({self.label})" if self.label else ""
        return f"{self.cliente} – {self.provider}{label}"

    @classmethod
    def get_active_token(cls, cliente_id: int, provider: str) -> str | None:
        if not cliente_id or not provider:
            return None
        row = (
            cls.objects.filter(cliente_id=cliente_id, provider=provider, ativo=True)
            .order_by("-updated_at", "-id")
            .first()
        )
        return (row.token or "").strip() if row else None
