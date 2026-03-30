# OPERATIONS

## Politica de publicacao

- Padrao operacional: toda subida e validacao deve ocorrer primeiro em **homologacao**.
- Producao so pode ser atualizada mediante comando explicito do solicitante.
- Sem comando explicito de producao, **nao** reiniciar `gunicorn-feedeliza.service`.

## Documentacao

- Visao geral: `README.md`
- Arquitetura: `docs/ARCHITECTURE.md`
- Manutencao por IA: `docs/AI_MAINTENANCE.md`
- Plano do novo shell UI: `docs/plans/layout-shell-migration.md`
- Contratos internos: `docs/contracts/runtime-state.md`
- Contratos externos: `docs/contracts/external-integrations.md`
- Contrato de UI do shell: `docs/contracts/ui-shell.md`

## Publer analytics sync (systemd)

O sync automatico roda via systemd a cada 4 horas e executa:
- `/var/www/feedeliza.com/scripts/publer_sync_analytics.sh`

### Unidades
- Service: `/etc/systemd/system/feedeliza-publer-analytics.service`
- Timer: `/etc/systemd/system/feedeliza-publer-analytics.timer`

### Ver status
```
systemctl status feedeliza-publer-analytics.timer
systemctl status feedeliza-publer-analytics.service
```

### Rodar agora (manual)
```
cd /var/www/feedeliza.com
./.venv/bin/python manage.py publer_sync_analytics --period 7 --force
./.venv/bin/python manage.py publer_sync_analytics --period 30 --force
./.venv/bin/python manage.py publer_sync_analytics --period 90 --force
```

### Recarregar/ativar timer
```
systemctl daemon-reload
systemctl enable --now feedeliza-publer-analytics.timer
```

### Ajustar horario
Edite `/etc/systemd/system/feedeliza-publer-analytics.timer` e altere `OnCalendar`.
Depois:
```
systemctl daemon-reload
systemctl restart feedeliza-publer-analytics.timer
```

### Observacoes
- O sync depende do token Publer e do scope `analytics`.
- As contas precisam estar vinculadas em `/clientes/<id>/publer/`.

## Aplicacao web (Gunicorn)

Sempre que houver alteracoes em:

- codigo Python;
- templates;
- arquivos em `static/`;

rode a sequencia abaixo no Feedeliza:

```bash
cd /var/www/feedeliza.com
bash scripts/restart_feedeliza.sh --target hml
sudo systemctl is-active gunicorn-feedeliza-hml.service
sudo systemctl status gunicorn-feedeliza-hml.service --no-pager
```

### Unidades
- Producao: `gunicorn-feedeliza.service` (`127.0.0.1:8011`)
- Homologacao: `gunicorn-feedeliza-hml.service` (`127.0.0.1:8111`)

### Script oficial
- `scripts/restart_feedeliza.sh`

Comandos:
```bash
cd /var/www/feedeliza.com
bash scripts/restart_feedeliza.sh --target hml
bash scripts/restart_feedeliza.sh --target producao --confirm-production --reason "motivo"
```

### Runtime por ambiente

Arquivos carregados pelos servicos:
- base: `/etc/default/feedeliza`
- overlay homologacao: `/etc/default/feedeliza-hml`

Variaveis relevantes:
- `DJANGO_ENV`
- `DJANGO_DEBUG`
- `DJANGO_SECRET_KEY`
- `DJANGO_ALLOWED_HOSTS`
- `DJANGO_CSRF_TRUSTED_ORIGINS`
- `POSTGRES_DB`
- `POSTGRES_USER`
- `POSTGRES_PASSWORD`
- `POSTGRES_HOST`
- `POSTGRES_PORT`
- `POSTGRES_SSLMODE`
- `POSTGRES_SEARCH_PATH`
- `PLACID_API_KEY`
- `PUBLER_API_TOKEN`
- `N8N_WEBHOOK_URL`

### Hostnames

- producao: `https://feedeliza.com/`
- homologacao planejada: `https://hml.feedeliza.com/`
