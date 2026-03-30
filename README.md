# Feedeliza

Aplicacao Django para operacao editorial multicliente.

O sistema concentra cinco fluxos principais:
- gestao de clientes e permissoes por cliente;
- redacao e publicacao de artigos WordPress;
- geracao e edicao de carrosseis com templates do Placid;
- envio de carrosseis para redes via Publer;
- planejamento e notificacoes internas.

## Stack

- Python 3.10
- Django
- PostgreSQL em runtime
- SQLite in-memory em `manage.py test` por padrao
- WhiteNoise para assets estaticos
- DRF + drf-spectacular para API/documentacao

## Estrutura de Apps

- `carrossel`: criacao, preview, templates/slots Placid, auditoria e aprovacao de carrosseis.
- `wordpress`: cache local de posts/categorias, edicao, aprovacao, publicacao e vinculo com carrosseis.
- `publer`: workspaces, contas, vinculo por cliente, publicacao social e analytics.
- `planejamento`: agenda generica para posts e carrosseis.
- `notificacoes`: notificacoes internas e coalescencia de eventos.
- `clientes`: cadastro de clientes, usuarios vinculados e credenciais por cliente.
- `api`: router dinamico DRF para os apps liberados em `API_ALLOWED_APPS`.

## Comandos uteis

```bash
cd /var/www/feedeliza.com
./.venv/bin/python manage.py check
./.venv/bin/python manage.py test
./.venv/bin/python manage.py runserver
./.venv/bin/python manage.py collectstatic --noinput
```

Forcar testes contra PostgreSQL:

```bash
FEEDELIZA_TEST_USE_POSTGRES=1 ./.venv/bin/python manage.py test
```

## Configuracao de ambiente

- O codigo nao carrega mais segredos do repositorio. Use variaveis de ambiente ou um arquivo no formato de `/etc/default/feedeliza`.
- Exemplo de variaveis obrigatorias: `.env.example`
- Integracoes externas movidas para ambiente:
  - `DJANGO_SECRET_KEY`
  - `POSTGRES_*`
  - `PLACID_API_KEY`
  - `PUBLER_API_TOKEN`
  - `N8N_WEBHOOK_URL`

## Operacao

- Sync manual do Publer analytics: ver `OPERATIONS.md`
- Restart homologacao-first: `bash scripts/restart_feedeliza.sh --target hml`
- Restart producao: `bash scripts/restart_feedeliza.sh --target producao --confirm-production --reason "motivo"`
- Swagger UI: `/docs/`
- Schema OpenAPI: `/schema/`

## Documentacao

- Arquitetura: `docs/ARCHITECTURE.md`
- Manutencao por IA: `docs/AI_MAINTENANCE.md`
- Plano do novo shell UI: `docs/plans/layout-shell-migration.md`
- Contratos de estado interno: `docs/contracts/runtime-state.md`
- Contratos de integracoes externas: `docs/contracts/external-integrations.md`
- Contrato de UI do shell: `docs/contracts/ui-shell.md`
