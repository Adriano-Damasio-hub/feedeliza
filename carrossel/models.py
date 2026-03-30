from django.db import models
from django.conf import settings






class CarouselType(models.Model):
    """
    Mantido 100% para compatibilidade.
    Os campos placid_template_capa / placid_template_interno continuam sendo fallback.

    NOVO:
      - kind: single|carrossel (não quebra legado)
    """
    KIND_SINGLE = "single"
    KIND_CARROSSEL = "carrossel"
    KIND_CHOICES = (
        (KIND_SINGLE, "Single"),
        (KIND_CARROSSEL, "Carrossel"),
    )

    nome = models.CharField(max_length=100, unique=True)

    # NOVO (não quebra nada)
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default=KIND_CARROSSEL)

    # Fallback (legado)
    placid_template_capa = models.CharField(max_length=64)
    placid_template_interno = models.CharField(max_length=64)

    n8n_webhook_url = models.URLField(blank=True, null=True)
    ativo = models.BooleanField(default=True)

    # ✅ Cliente real (já existe no seu estado atual)
    cliente = models.ForeignKey(
        "clientes.Cliente",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="carousel_types",
        help_text="Se definido, este tipo pertence a um cliente específico. Se vazio, é um tipo global (staff).",
    )

    # Publer
    publer_provider = models.CharField(
        max_length=50,
        blank=True,
        default="",
        help_text="Rede social destino (provider Publer). Ex.: instagram, facebook, linkedin.",
    )
    publer_content_type = models.CharField(
        max_length=50,
        blank=True,
        default="",
        help_text="Formato do post no Publer. Ex.: carousel, reel, story, article.",
    )

    publer_account = models.ForeignKey(
        "publer.ClientePublerAccount",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="carousel_types",
        help_text="Conta Publer destino (vinculada ao cliente). Se vazio, pode usar apenas provider (modo legado).",
    )

    def __str__(self):
        return self.nome
    
class PlacidTemplate(models.Model):
    """
    Cadastro robusto de templates do Placid.
    - uuid: o identificador usado na API do Placid
    - nome/label: para a UI/admin
    """
    cliente = models.ForeignKey(
        "clientes.Cliente",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="placid_templates",
        help_text="Se definido, este template é específico de um cliente. Se vazio, é global (staff).",
    )

    uuid = models.CharField(max_length=64, unique=True)
    nome = models.CharField(max_length=120)
    label = models.CharField(max_length=120, blank=True)
    ativo = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nome", "id"]

    def __str__(self):
        human = self.label.strip() or self.nome.strip()
        return f"{human} ({self.uuid})"


class CarouselTypeTemplate(models.Model):
    """
    Liga um CarouselType a um ou mais PlacidTemplate(s), com papel/ordem.

    COMPAT:
      - Mantém roles antigas: capa|interno|extra
    NOVO:
      - Adiciona roles: single|inicio|meio|fim
    """

    # NOVOS
    ROLE_SINGLE = "single"
    ROLE_INICIO = "inicio"
    ROLE_MEIO = "meio"
    ROLE_FIM = "fim"

    # LEGADOS
    ROLE_CAPA = "capa"
    ROLE_INTERNO = "interno"
    ROLE_EXTRA = "extra"

    ROLE_CHOICES = (
        (ROLE_SINGLE, "Single"),
        (ROLE_INICIO, "Início"),
        (ROLE_MEIO, "Meio"),
        (ROLE_FIM, "Fim"),
        (ROLE_CAPA, "Capa (legado)"),
        (ROLE_INTERNO, "Interno (legado)"),
        (ROLE_EXTRA, "Extra (legado)"),
    )

    tipo = models.ForeignKey(
        CarouselType,
        on_delete=models.CASCADE,
        related_name="type_templates",
    )
    template = models.ForeignKey(
        "PlacidTemplate",
        on_delete=models.PROTECT,
        related_name="used_by_types",
    )

    role = models.CharField(max_length=20, choices=ROLE_CHOICES)
    ordem = models.PositiveSmallIntegerField(default=1)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["tipo_id", "role", "ordem", "id"]
        indexes = [
            models.Index(fields=["tipo", "role", "ordem", "ativo"]),
            models.Index(fields=["template", "ativo"]),
        ]

    def __str__(self):
        return f"{self.tipo.nome} -> {self.template} ({self.role} #{self.ordem})"


class Carousel(models.Model):
    """
    Um carrossel gerado a partir de um texto enviado.
    """
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="carousels",
    )

    # NOVO: a qual cliente este carrossel pertence
    cliente = models.ForeignKey(
        "clientes.Cliente",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="carousels",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    original_text = models.TextField()
    total_paginas = models.PositiveSmallIntegerField()

    legenda = models.TextField(blank=True)
    hashtags = models.JSONField(default=list, blank=True)

    raw_json = models.JSONField(null=True, blank=True)

    tipo = models.ForeignKey(
        "CarouselType",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="carrosseis",
    )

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
        related_name="carousel_approvals",
    )

    def __str__(self):
        return f"Carousel #{self.pk} ({self.total_paginas} páginas)"


class CarouselPage(models.Model):
    carousel = models.ForeignKey(
        "Carousel",
        on_delete=models.CASCADE,
        related_name="pages",
    )
    index = models.PositiveSmallIntegerField()
    pagina_label = models.CharField(max_length=10, blank=True, default="")

    titulo = models.CharField(max_length=120, blank=True)
    subtitulo = models.CharField(max_length=200, blank=True)
    texto = models.TextField(blank=True)

    foto = models.ImageField(
        upload_to="placid_assets/fotos/",
        null=True,
        blank=True,
    )

    # NOVO: template por página (opcional; não quebra legado)
    placid_template = models.ForeignKey(
        "PlacidTemplate",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="pages",
        help_text="Template escolhido para esta página (via webhook ou seleção no preview).",
    )

    def is_capa(self):
        return self.index == 0 or self.pagina_label == "Capa"

    def __str__(self):
        return f"CarouselPage #{self.pk} (carousel={self.carousel_id}, index={self.index})"

# models.py
from django.db import models

class PlacidSlot(models.Model):
    KIND_TEXT = "text"
    KIND_IMAGE_STATIC = "image_static"
    KIND_IMAGE_CUSTOM = "image_custom"

    KIND_CHOICES = [
        (KIND_TEXT, "Texto"),
        (KIND_IMAGE_STATIC, "Imagem estática (assets)"),
        (KIND_IMAGE_CUSTOM, "Imagem customizada (upload)"),
    ]

    TEXT_TITLE = "title"
    TEXT_PARAGRAPH = "paragraph"
    TEXT_KIND_CHOICES = [
        (TEXT_TITLE, "Título"),
        (TEXT_PARAGRAPH, "Parágrafo"),
    ]

    code = models.CharField(max_length=80, unique=True)
    label = models.CharField(max_length=120)
    ativo = models.BooleanField(default=True)

    # NOVO
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default=KIND_TEXT)

    # NOVO (só faz sentido se kind == text)
    text_kind = models.CharField(max_length=20, choices=TEXT_KIND_CHOICES, default=TEXT_TITLE)
    text_max_length = models.IntegerField(blank=True, null=True)

    # compatibilidade: se você já tem template_tipo etc, mantém

    @property
    def is_image(self):
        # para não quebrar template/view antigos que usam slot.is_image
        return self.kind in (self.KIND_IMAGE_STATIC, self.KIND_IMAGE_CUSTOM)

    @property
    def is_static_image(self):
        return self.kind == self.KIND_IMAGE_STATIC

    @property
    def is_custom_image(self):
        return self.kind == self.KIND_IMAGE_CUSTOM

    @property
    def is_text(self):
        return self.kind == self.KIND_TEXT

# models.py
from django.conf import settings

class CarouselPageSlotUpload(models.Model):
    page = models.ForeignKey("CarouselPage", on_delete=models.CASCADE, related_name="slot_uploads")
    slot = models.ForeignKey("PlacidSlot", on_delete=models.CASCADE, related_name="page_uploads")

    image = models.ImageField(upload_to="carrossel/slot_uploads/")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("page", "slot")


class PlacidTemplateSlot(models.Model):
    """
    Mapeia quais slots são compatíveis com um determinado template do Placid.

    Isso NÃO quebra o que existe hoje:
    - Se você não cadastrar nada aqui, o sistema continua exibindo/aceitando todos os slots ativos.
    - Se cadastrar, o preview e a captura de seleções passam a respeitar compatibilidade.
    """
    template = models.ForeignKey(
        PlacidTemplate,
        on_delete=models.CASCADE,
        related_name="template_slots",
    )
    slot = models.ForeignKey(
        PlacidSlot,
        on_delete=models.PROTECT,
        related_name="in_templates",
    )

    required = models.BooleanField(default=False)
    ativo = models.BooleanField(default=True)

    # NOVO: ordem de exibição no preview
    ordem = models.PositiveSmallIntegerField(default=1)

    class Meta:
        unique_together = ("template", "slot")
        indexes = [
            models.Index(fields=["template", "ativo"]),
            models.Index(fields=["slot", "ativo"]),
            # opcional, mas útil
            models.Index(fields=["template", "ativo", "ordem"]),
        ]
        ordering = ["template_id", "ordem", "-required", "slot_id"]
    def __str__(self):
        return f"{self.template.uuid} -> {self.slot.code}"


class PlacidImageAsset(models.Model):
    """
    Banco de imagens por slot do Placid.
    """
    cliente = models.ForeignKey(
        "clientes.Cliente",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="placid_assets",
        help_text="Asset pertence a um cliente (recomendado). Se vazio, é global (staff).",
    )

    name = models.CharField(max_length=100)

    slot = models.ForeignKey(
        PlacidSlot,
        on_delete=models.CASCADE,
        related_name="assets",
    )

    image = models.ImageField(upload_to="placid_assets/")
    ativo = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} -> {self.slot}"


class CarouselPageSlotSelection(models.Model):
    """
    Escolha de qual asset usar em qual página e slot.
    """
    page = models.ForeignKey(
        CarouselPage,
        on_delete=models.CASCADE,
        related_name="slot_selections",
    )
    slot = models.ForeignKey(
        PlacidSlot,
        on_delete=models.CASCADE,
        related_name="page_selections",
    )
    asset = models.ForeignKey(
        PlacidImageAsset,
        on_delete=models.CASCADE,
        related_name="page_selections",
    )

    class Meta:
        unique_together = ("page", "slot")

    def __str__(self):
        return f"Page {self.page_id} / Slot {self.slot.code} -> Asset {self.asset_id}"

class CarouselPageSlotText(models.Model):
    page = models.ForeignKey(
        CarouselPage,
        on_delete=models.CASCADE,
        related_name="slot_texts",
    )
    slot = models.ForeignKey(
        PlacidSlot,
        on_delete=models.CASCADE,
        related_name="page_texts",
    )
    value = models.TextField(blank=True)

    class Meta:
        unique_together = ("page", "slot")

    def __str__(self):
        return f"Page {self.page_id} / Slot {self.slot.code} (text)"


class CarouselAuditLog(models.Model):
    """
    Log/auditoria de alterações feitas no preview do carrossel.
    Registra: onde, o que mudou (old/new), quando e quem.
    Sempre vinculado ao Carousel; opcionalmente vinculado a uma página e/ou slot.
    """

    ACTION_UPDATE = "update"
    ACTION_CREATE = "create"
    ACTION_DELETE = "delete"
    ACTION_REORDER = "reorder"
    ACTION_PUBLISH = "publish"

    ACTION_CHOICES = [
        (ACTION_UPDATE, "Update"),
        (ACTION_CREATE, "Create"),
        (ACTION_DELETE, "Delete"),
        (ACTION_REORDER, "Reorder"),
        (ACTION_PUBLISH, "Publish"),
    ]

    carousel = models.ForeignKey(
        "Carousel",
        on_delete=models.CASCADE,
        related_name="audit_logs",
    )

    # opcional: qual página foi afetada
    page = models.ForeignKey(
        "CarouselPage",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )

    # opcional: qual slot foi afetado (quando aplicável)
    slot = models.ForeignKey(
        "PlacidSlot",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="carousel_audit_logs",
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
            models.Index(fields=["carousel", "-created_at"]),
            models.Index(fields=["carousel", "page", "-created_at"]),
            models.Index(fields=["carousel", "slot", "-created_at"]),
        ]

    def __str__(self):
        return f"CarouselAuditLog(carousel_id={self.carousel_id}, action={self.action}, field={self.field})"
