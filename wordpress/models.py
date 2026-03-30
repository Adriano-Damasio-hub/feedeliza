from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils import timezone


class WPCategory(models.Model):
    """
    Cache local de categorias do WordPress por cliente.
    """
    cliente = models.ForeignKey("clientes.Cliente", on_delete=models.CASCADE, related_name="wp_categories")

    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120, blank=True, null=True)

    # ID real no WP (wp/v2/categories/{id})
    wp_id = models.PositiveIntegerField(blank=True, null=True)

    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = [("cliente", "name")]
        indexes = [
            models.Index(fields=["cliente", "name"]),
            models.Index(fields=["cliente", "wp_id"]),
        ]

    def __str__(self) -> str:
        return f"{self.name} (cliente={self.cliente_id})"


class WPPost(models.Model):
    STATUS_CHOICES = [
        ("draft", "Rascunho"),
        ("publish", "Publicado"),
        ("pending", "Pendente"),
        ("private", "Privado"),
        ("future", "Agendado"),
    ]

    cliente = models.ForeignKey("clientes.Cliente", on_delete=models.CASCADE, related_name="wp_posts")

    title = models.CharField(max_length=220)
    content = models.TextField(blank=True, null=True)
    excerpt = models.TextField(blank=True, null=True)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="draft")

    APPROVAL_PENDING = "pending"
    APPROVAL_APPROVED = "approved"
    APPROVAL_REJECTED = "rejected"
    APPROVAL_REDO = "redo"
    APPROVAL_CHOICES = [
        (APPROVAL_PENDING, "Pendente"),
        (APPROVAL_APPROVED, "Aprovado"),
        (APPROVAL_REJECTED, "Rejeitado"),
        (APPROVAL_REDO, "Refazer"),
    ]

    approval_status = models.CharField(max_length=20, choices=APPROVAL_CHOICES, default=APPROVAL_PENDING)
    approval_comment = models.TextField(blank=True, default="")
    approval_updated_at = models.DateTimeField(blank=True, null=True)
    approval_updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="wp_post_approvals",
    )

    # categorias (cache local); na hora de publicar, garantimos wp_id no WP
    categories = models.ManyToManyField(WPCategory, blank=True, related_name="posts")

    # imagem destacada: pode ser upload local
    featured_image = models.ImageField(upload_to="wordpress/featured/", blank=True, null=True)

    # ou, se quiser, URL externa (opcional)
    featured_image_url = models.URLField(blank=True, null=True)

    # retorno da publicação
    wp_post_id = models.PositiveIntegerField(blank=True, null=True)
    wp_link = models.URLField(blank=True, null=True)

    wp_api_base = models.URLField(blank=True, null=True)  # ex.: https://site/wp-json/wp/v2
    wp_jwt_prefix = models.CharField(max_length=50, blank=True, null=True)  # prefix detectado

    last_published_at = models.DateTimeField(blank=True, null=True)
    last_error = models.TextField(blank=True, null=True)

    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["cliente", "status", "created_at"]),
            models.Index(fields=["cliente", "wp_post_id"]),
        ]

    def __str__(self) -> str:
        return f"{self.title} (cliente={self.cliente_id})"

class WPPostCarouselLink(models.Model):
    """
    Liga um WPPost (artigo local) a um Carousel (carrossel do app carrossel).

    - Um artigo pode ter vários carrosséis (ex.: versões A/B)
    - Um carrossel pode ser reaproveitado (se você quiser no futuro)
    """
    post = models.ForeignKey(
        "wordpress.WPPost",
        on_delete=models.CASCADE,
        related_name="carousel_links",
    )
    carousel = models.ForeignKey(
        "carrossel.Carousel",
        on_delete=models.CASCADE,
        related_name="wordpress_links",
    )
    is_primary = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = (("post", "carousel"),)
        indexes = [
            models.Index(fields=["post"]),
            models.Index(fields=["carousel"]),
        ]

    def __str__(self) -> str:
        return f"WPPost#{self.post_id} -> Carousel#{self.carousel_id}"


class WPPostAuditLog(models.Model):
    """
    Log/auditoria de alterações feitas em posts WordPress.
    Registra: onde, o que mudou (old/new), quando e quem.
    """

    ACTION_UPDATE = "update"
    ACTION_CREATE = "create"
    ACTION_DELETE = "delete"
    ACTION_PUBLISH = "publish"
    ACTION_APPROVAL = "approval"

    ACTION_CHOICES = [
        (ACTION_UPDATE, "Update"),
        (ACTION_CREATE, "Create"),
        (ACTION_DELETE, "Delete"),
        (ACTION_PUBLISH, "Publish"),
        (ACTION_APPROVAL, "Approval"),
    ]

    post = models.ForeignKey(
        "wordpress.WPPost",
        on_delete=models.CASCADE,
        related_name="audit_logs",
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="wp_post_audit_logs",
    )

    action = models.CharField(max_length=20, choices=ACTION_CHOICES, default=ACTION_UPDATE)

    # "onde" (texto amigável)
    where = models.CharField(max_length=255, blank=True, default="")

    # "qual" (campo alterado)
    field = models.CharField(max_length=120, blank=True, default="")

    # "qual foi" (old -> new)
    old_value = models.TextField(blank=True, default="")
    new_value = models.TextField(blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["post", "-created_at"]),
            models.Index(fields=["post", "action", "-created_at"]),
        ]

    def __str__(self) -> str:
        return f"WPPostAuditLog(post_id={self.post_id}, action={self.action}, field={self.field})"
