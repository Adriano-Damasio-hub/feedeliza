from __future__ import annotations

from django.db import models
from django.utils import timezone


class PublerSettings(models.Model):
    """
    Guarda o token único da agência (singleton).
    Alternativa: colocar em settings (env var). Aqui é mais fácil de gerenciar via admin.
    """
    token = models.CharField(max_length=255, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Publer - Configuração"
        verbose_name_plural = "Publer - Configuração"

    def save(self, *args, **kwargs):
        self.pk = 1  # singleton
        super().save(*args, **kwargs)

    @classmethod
    def get_solo(cls) -> "PublerSettings":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self) -> str:
        return "Configuração Publer (token)"


class PublerWorkspace(models.Model):
    publer_id = models.CharField(max_length=264, unique=True, db_index=True)  # workspace
    name = models.CharField(max_length=255, blank=True, default="")
    raw = models.JSONField(default=dict, blank=True)
    synced_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Publer - Workspace"
        verbose_name_plural = "Publer - Workspaces"
        ordering = ["name", "publer_id"]

    def __str__(self) -> str:
        return f"{self.name or 'Workspace'} (#{self.publer_id})"


class PublerAccount(models.Model):
    workspace = models.ForeignKey(PublerWorkspace, on_delete=models.CASCADE, related_name="accounts")

    publer_id = models.CharField(max_length=264, db_index=True)  # account
    provider = models.CharField(max_length=250, blank=True, default="")  # instagram, facebook, linkedin, etc.
    name = models.CharField(max_length=255, blank=True, default="")
    social_id = models.CharField(max_length=255, blank=True, default="")
    picture_url = models.URLField(max_length=2048, blank=True, default="")
    account_type = models.CharField(max_length=250, blank=True, default="")  # page/profile/blog...
    raw = models.JSONField(default=dict, blank=True)

    synced_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Publer - Conta"
        verbose_name_plural = "Publer - Contas"
        unique_together = (("workspace", "publer_id"),)
        ordering = ["provider", "name", "publer_id"]

    def __str__(self) -> str:
        p = self.provider or "provider"
        return f"{p}: {self.name or self.publer_id}"


class ClientePublerConfig(models.Model):
    """
    Um cliente usa um workspace da Publer.
    """
    try:
        from clientes.models import Cliente  # type: ignore
    except Exception:  # pragma: no cover
        Cliente = None  # evita quebra de import em migração/ambiente

    cliente = models.OneToOneField(
        "clientes.Cliente",
        on_delete=models.CASCADE,
        related_name="publer_config",
    )
    workspace = models.ForeignKey(PublerWorkspace, on_delete=models.SET_NULL, null=True, blank=True)
    enabled = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Cliente - Publer Config"
        verbose_name_plural = "Clientes - Publer Config"

    def __str__(self) -> str:
        return f"PublerConfig: Cliente #{self.cliente_id}"

    @property
    def workspace_publer_id(self) -> str | None:
        return self.workspace.publer_id if self.workspace_id else None


class ClientePublerAccount(models.Model):
    """
    Mapeia, por cliente, qual conta será usada em cada rede.
    Ex.: Cliente X -> provider=instagram -> account=PublerAccount(IG da empresa)
    """
    PROVIDER_INSTAGRAM = "instagram"
    PROVIDER_FACEBOOK = "facebook"
    PROVIDER_LINKEDIN = "linkedin"
    PROVIDER_TWITTER = "twitter"
    PROVIDER_YOUTUBE = "youtube"
    PROVIDER_TIKTOK = "tiktok"
    PROVIDER_PINTEREST = "pinterest"
    PROVIDER_GOOGLE = "google"  # ex. Google Business Profile

    PROVIDER_CHOICES = (
        (PROVIDER_INSTAGRAM, "Instagram"),
        (PROVIDER_FACEBOOK, "Facebook"),
        (PROVIDER_LINKEDIN, "LinkedIn"),
        (PROVIDER_TWITTER, "X/Twitter"),
        (PROVIDER_YOUTUBE, "YouTube"),
        (PROVIDER_TIKTOK, "TikTok"),
        (PROVIDER_PINTEREST, "Pinterest"),
        (PROVIDER_GOOGLE, "Google"),
    )

    config = models.ForeignKey(ClientePublerConfig, on_delete=models.CASCADE, related_name="linked_accounts")
    provider = models.CharField(max_length=50, choices=PROVIDER_CHOICES)
    account = models.ForeignKey(PublerAccount, on_delete=models.PROTECT, related_name="cliente_links")

    is_default = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Cliente - Conta Publer"
        verbose_name_plural = "Clientes - Contas Publer"
        unique_together = (("config", "provider"),)

    def __str__(self) -> str:
        return f"Cliente #{self.config.cliente_id} -> {self.provider} -> {self.account_id}"


class PublerAnalyticsChart(models.Model):
    """
    Catálogo de charts disponíveis no workspace (cache local).
    """
    workspace = models.ForeignKey(PublerWorkspace, on_delete=models.CASCADE, related_name="analytics_charts")
    chart_id = models.CharField(max_length=120, db_index=True)
    title = models.CharField(max_length=255, blank=True, default="")
    group_id = models.CharField(max_length=80, blank=True, default="")
    tooltip = models.CharField(max_length=255, blank=True, default="")
    chart_type = models.CharField(max_length=60, blank=True, default="")
    last_value = models.BooleanField(default=False)
    show_percentage = models.BooleanField(default=False)
    raw = models.JSONField(default=dict, blank=True)
    synced_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "Publer - Analytics Chart"
        verbose_name_plural = "Publer - Analytics Charts"
        unique_together = (("workspace", "chart_id"),)
        indexes = [
            models.Index(fields=["workspace", "group_id"]),
            models.Index(fields=["workspace", "chart_id"]),
        ]

    def __str__(self) -> str:
        return f"{self.chart_id} ({self.workspace_id})"


class PublerChartSnapshot(models.Model):
    """
    Snapshot por conta e chart (para o período escolhido).
    """
    account = models.ForeignKey(PublerAccount, on_delete=models.CASCADE, related_name="analytics_snapshots")
    chart_id = models.CharField(max_length=120, db_index=True)
    period_days = models.PositiveSmallIntegerField(default=7)
    date_from = models.DateField()
    date_to = models.DateField()

    current = models.JSONField(default=dict, blank=True)
    previous = models.JSONField(default=dict, blank=True)
    total_current = models.FloatField(null=True, blank=True)
    total_previous = models.FloatField(null=True, blank=True)
    last_value_current = models.FloatField(null=True, blank=True)
    last_value_previous = models.FloatField(null=True, blank=True)
    synced_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "Publer - Chart Snapshot"
        verbose_name_plural = "Publer - Chart Snapshots"
        unique_together = (("account", "chart_id", "period_days", "date_from", "date_to"),)
        indexes = [
            models.Index(fields=["account", "period_days"]),
            models.Index(fields=["chart_id", "period_days"]),
        ]

    def __str__(self) -> str:
        return f"{self.chart_id} ({self.account_id}) {self.period_days}d"


class PublerPostInsightsSnapshot(models.Model):
    account = models.ForeignKey(PublerAccount, on_delete=models.CASCADE, related_name="post_insights_snapshots")
    period_days = models.PositiveSmallIntegerField(default=7)
    date_from = models.DateField()
    date_to = models.DateField()
    sort_by = models.CharField(max_length=40, blank=True, default="engagement")
    sort_type = models.CharField(max_length=8, blank=True, default="DESC")
    data = models.JSONField(default=dict, blank=True)
    synced_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "Publer - Post Insights Snapshot"
        verbose_name_plural = "Publer - Post Insights Snapshots"
        unique_together = (("account", "period_days", "date_from", "date_to", "sort_by", "sort_type"),)
        indexes = [
            models.Index(fields=["account", "period_days"]),
        ]

    def __str__(self) -> str:
        return f"PostInsights ({self.account_id}) {self.period_days}d"


class PublerHashtagInsightsSnapshot(models.Model):
    account = models.ForeignKey(PublerAccount, on_delete=models.CASCADE, related_name="hashtag_insights_snapshots")
    period_days = models.PositiveSmallIntegerField(default=7)
    date_from = models.DateField()
    date_to = models.DateField()
    sort_by = models.CharField(max_length=40, blank=True, default="posts")
    sort_type = models.CharField(max_length=8, blank=True, default="DESC")
    query = models.CharField(max_length=120, blank=True, default="")
    data = models.JSONField(default=dict, blank=True)
    synced_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "Publer - Hashtag Insights Snapshot"
        verbose_name_plural = "Publer - Hashtag Insights Snapshots"
        unique_together = (("account", "period_days", "date_from", "date_to", "sort_by", "sort_type", "query"),)
        indexes = [
            models.Index(fields=["account", "period_days"]),
        ]

    def __str__(self) -> str:
        return f"HashtagInsights ({self.account_id}) {self.period_days}d"
