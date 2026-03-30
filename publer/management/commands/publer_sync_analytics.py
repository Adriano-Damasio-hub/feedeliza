from __future__ import annotations

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from clientes.models import Cliente
from publer.analytics import build_publer_analytics_summary


class Command(BaseCommand):
    help = "Sincroniza snapshots de analytics do Publer para o dashboard."

    def add_arguments(self, parser):
        parser.add_argument("--cliente-id", type=int, default=0, help="Sincronizar apenas um cliente.")
        parser.add_argument("--period", type=int, default=30, help="Janela em dias (7, 30, 90).")
        parser.add_argument("--force", action="store_true", help="Forçar atualização ignorando cache.")

    def handle(self, *args, **options):
        period_days = options["period"]
        if period_days not in (7, 30, 90):
            self.stderr.write("Período inválido. Use 7, 30 ou 90.")
            return

        now = timezone.localdate()
        date_from = now - timedelta(days=period_days - 1)

        cliente_id = options.get("cliente_id") or 0
        if cliente_id:
            clientes = list(Cliente.objects.filter(id=cliente_id))
        else:
            clientes = list(Cliente.objects.all())

        if not clientes:
            self.stdout.write("Nenhum cliente encontrado.")
            return

        self.stdout.write(f"Sincronizando analytics para {len(clientes)} cliente(s)...")
        build_publer_analytics_summary(
            clientes,
            period_days=period_days,
            date_from=date_from,
            date_to=now,
            auto_sync=True,
            force_sync=options.get("force", False),
        )
        self.stdout.write("Sincronização concluída.")
