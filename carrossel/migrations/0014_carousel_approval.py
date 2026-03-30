from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("carrossel", "0013_carouseltype_publer_account_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="carousel",
            name="approval_status",
            field=models.CharField(
                choices=[
                    ("pending", "Pendente"),
                    ("approved", "Aprovado"),
                    ("rejected", "Rejeitado"),
                    ("redo", "Refazer"),
                ],
                default="pending",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="carousel",
            name="approval_comment",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="carousel",
            name="approval_updated_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="carousel",
            name="approval_updated_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=models.SET_NULL,
                related_name="carousel_approvals",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
    ]
