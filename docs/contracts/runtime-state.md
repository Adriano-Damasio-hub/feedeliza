# Contratos de Estado Interno

## 1. Permissoes por cliente

### Fonte de verdade

- `clientes.ClienteUser`

### Regras

- `owner` e `editor` podem editar e publicar.
- `viewer` e somente leitura.
- Staff ignora essas restricoes.

## 2. Contrato de `WPPost`

### Campos operacionais relevantes

- `title`
- `content`
- `excerpt`
- `status`
- `featured_image`
- `featured_image_url`
- `approval_status`
- `wp_post_id`
- `wp_link`

### Regras

- O endpoint de publicacao deve persistir o formulario local antes do push remoto quando o payload completo esta presente.
- O botao `Publicar agora` sempre forca `status=publish`.
- Edicao normal reseta aprovacao para `pending`.
- Publicacao nao deve descartar alteracoes nao salvas do formulario.

## 3. Contrato de `Carousel`

### Regras estruturais

- `CarouselPage.index` define a ordem real.
- `index=0` e sempre a capa.
- `raw_json` armazena o payload original e snapshots auxiliares persistidos.

### Snapshot de imagens do Placid

Chave persistida:

```json
{
  "_placid_images": [
    {
      "indice": 0,
      "pagina": "Capa",
      "status": "finished",
      "image_url": "https://...",
      "id": "placid-image-id",
      "polling_url": "https://...",
      "erro": null
    }
  ]
}
```

### Regras

- `Carousel.raw_json["_placid_images"]` e a fonte oficial.
- A sessao `placid_images_by_carousel` e apenas espelho ou fallback legado.
- Se existir somente na sessao, o sistema deve migrar o snapshot para `raw_json` em lazy mode.

## 4. Sessoes utilizadas

### Sessoes ativas no fluxo

- `active_cliente_id`: cliente ativo de contexto.
- `carrossel_id`: carrossel corrente no preview.
- `carrossel_prefill_text`: texto vindo de fluxo anterior.
- `carrossel_prefill_post_id`: artigo WordPress que originou o carrossel.
- `carrossel_prefill_tipo_id`: tipo pre-selecionado.
- `carrossel_prefill_featured_image_url`: imagem destacada pre-preenchida.
- `publer_jobs_by_carousel`: metadados do ultimo job no Publer.
- `placid_images_by_carousel`: legado; nao usar como fonte de verdade nova.

### Regra

- Se um dado precisa sobreviver a sessao ou alimentar outro subsistema, ele deve ir para o banco.

## 5. Planejamento

### Modelo

- `planejamento.PlanningItem`

### Regras

- Um item por alvo (`content_type`, `object_id`).
- `kind` deve ser `post` ou `carousel`.
- `planned_date` e `planned_time` sao independentes e opcionais.

## 6. Auditoria

### WordPress

- Modelo: `WPPostAuditLog`
- Acoes: `create`, `update`, `publish`, `approval`, `delete`

### Carrossel

- Modelo: `CarouselAuditLog`
- Deve registrar mudancas relevantes de pagina, ordem, slot e publicacao.

## 7. Estaticos

### Fonte

- `carrossel/static/`
- `static/`
- demais `app/static/`

### Build

- `STATIC_ROOT = /var/www/feedeliza.com/staticfiles` por padrao

### Regra

- Nao versionar saida de `collectstatic`.
