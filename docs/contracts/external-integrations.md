# Contratos de Integracoes Externas

## 1. WordPress

### Credenciais

- `Cliente.wordpress_site_url`
- `Cliente.wordpress_token`

### Contrato funcional

- `wordpress/services.py` detecta `api_base` e prefixo JWT dinamicamente.
- Publicacao envia `title`, `content`, `excerpt`, `status`, `categories` e opcionalmente `featured_media`.
- Sync de posts usa `_embed=1` para tentar capturar a imagem destacada.

### Regras

- Sempre tolerar variacoes de payload do WP REST.
- `featured_image_url` local pode vir de multiplas formas no payload remoto.

## 2. Placid

### Entrada esperada

- `template_uuid`
- `layers`
- `create_now`
- `passthrough`

### Saida relevante

- `status`
- `image_url`
- `id`
- `polling_url`

### Regras

- A geracao de todas as paginas e de pagina unica deve produzir o mesmo shape de snapshot.
- O preview e o Publer dependem desse shape.

## 3. n8n

### Papel

- Transforma texto base em payload inicial de carrossel.

### Regras

- A resposta precisa conter `carousel`.
- O payload deve conter ao menos uma pagina valida.
- Cada pagina pode carregar `template_uuid`; se faltar, entra fallback por tipo.

## 4. Publer

### Credenciais e vinculo

- Token global: `PUBLER_API_TOKEN` ou `PublerSettings`
- Workspace por cliente: `ClientePublerConfig`
- Conta por provider: `ClientePublerAccount`

### Contrato de publicacao

1. Resolver `workspace_id` e `account_id`.
2. Fazer upload das midias.
3. Criar job de publicacao.
4. Persistir `job_id` na sessao para polling rapido.

### Payload relevante

- `provider`
- `content_type`
- `text`
- `media_ids`
- `link_url` opcional
- `scheduled_at` opcional

### Regras

- Se o campo `url` for rejeitado pelo workspace ou conta, o sistema deve tentar novamente sem `link_url`.
- O carrossel so pode ser enviado quando o snapshot de imagens estiver disponivel.

## 5. Notificacoes

### Saidas opcionais

- webhook (`NOTIFICATIONS_WEBHOOK_URL`)
- email (`NOTIFICATIONS_SEND_EMAIL`)

### Regra

- Falha de webhook ou email nunca deve quebrar o fluxo principal.

## 6. Ambiente

### Variaveis relevantes

- `POSTGRES_DB`
- `POSTGRES_USER`
- `POSTGRES_PASSWORD`
- `POSTGRES_HOST`
- `POSTGRES_PORT`
- `PLACID_API_KEY`
- `PUBLER_API_TOKEN`
- `DJANGO_STATIC_ROOT`
- `FEEDELIZA_TEST_USE_POSTGRES`

### Regras

- Runtime usa PostgreSQL por padrao.
- `manage.py test` usa SQLite in-memory por padrao.
- Para testar contra PostgreSQL, exporte `FEEDELIZA_TEST_USE_POSTGRES=1`.
