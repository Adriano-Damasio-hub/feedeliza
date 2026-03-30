# Arquitetura

## Visao geral

O Feedeliza e um backoffice editorial com autenticacao obrigatoria e navegacao centralizada em rotas Django server-rendered.

Fluxo macro:

1. `clientes` define quem pode operar cada cliente.
2. `wordpress` armazena o artigo local e publica no WordPress remoto.
3. `carrossel` gera a peca social a partir do artigo ou texto livre.
4. `publer` publica o carrossel nas redes conectadas.
5. `planejamento` agenda posts e carrosseis.
6. `notificacoes` comunica mudancas relevantes aos membros do cliente.

## Modulos e responsabilidades

### `clientes`

- Modelo raiz de tenancy logica do sistema.
- `ClienteUser` controla acesso por `owner`, `editor` e `viewer`.
- Tambem concentra tokens e credenciais por cliente.

### `wordpress`

- Mantem cache local de `WPCategory` e `WPPost`.
- O formulario local e a fonte de verdade da edicao antes do push remoto.
- `WPPostCarouselLink` liga artigo e carrossel.
- `WPPostAuditLog` registra mudancas de formulario, aprovacao e publicacao.

### `carrossel`

- `CarouselType` define o modelo funcional.
- `PlacidTemplate`, `PlacidSlot` e vinculos V2 controlam o contrato com o Placid.
- `Carousel` e `CarouselPage` guardam a peca gerada.
- `CarouselAuditLog` registra mudancas por pagina e slot.
- A capa e sempre a pagina `index=0`.

### `publer`

- Armazena workspaces e contas sincronizados.
- Resolve a conta de publicacao por cliente e provider.
- Faz upload das midias e cria o job de publicacao.
- Persiste snapshots de analytics.

### `planejamento`

- `PlanningItem` usa `GenericForeignKey` para anexar planejamento a `WPPost` ou `Carousel`.
- Existe no maximo um planejamento por alvo.

### `notificacoes`

- Gera notificacoes para usuarios vinculados ao cliente.
- Faz coalescencia de eventos recentes para reduzir ruido.

### `api`

- Expoe modelos de apps listados em `API_ALLOWED_APPS`.
- Router e viewsets sao montados dinamicamente a partir dos modelos registrados.

## Relacoes principais

- `Cliente` 1:N `ClienteUser`
- `Cliente` 1:N `WPPost`
- `Cliente` 1:N `Carousel`
- `WPPost` N:N `WPCategory`
- `WPPost` 1:N `WPPostAuditLog`
- `WPPost` N:N `Carousel` via `WPPostCarouselLink`
- `Carousel` 1:N `CarouselPage`
- `CarouselPage` 1:N textos, uploads e selecoes de slots
- `Cliente` 1:1 `ClientePublerConfig`
- `ClientePublerConfig` 1:N `ClientePublerAccount`
- `PlanningItem` 1:1 logico com o alvo generico

## Fluxos canonicos

### Artigo WordPress

1. Usuario cria ou edita um `WPPost`.
2. Ao salvar, o formulario local persiste no banco e registra auditoria.
3. Ao publicar, o endpoint persiste primeiro o payload do formulario atual e so depois chama `publicar_wp_post`.
4. Se houver vinculo com carrossel, o artigo pode alimentar o fluxo de `gerar post`.

### Carrossel

1. Entrada por texto livre ou a partir de um `WPPost`.
2. O n8n devolve o payload base do carrossel.
3. O preview edita paginas, slots, uploads e template por pagina.
4. O Placid gera as imagens e o snapshot fica persistido em `Carousel.raw_json["_placid_images"]`.
5. O Publer consome esse snapshot para publicar.

### Aprovacao

- Posts e carrosseis tem `approval_status`.
- Alteracoes editoriais normais resetam a aprovacao para `pending`.
- Publicacao nao depende tecnicamente de aprovacao, mas o fluxo de negocio usa esse estado em telas e planejamento.

## Estado e origem da verdade

- Dados editoriais: banco de dados.
- Miniaturas do Placid: `Carousel.raw_json["_placid_images"]`.
- Sessao: apenas contexto efemero e compatibilidade de legado.
- Assets estaticos de fonte: `*/static/` e `/static`.
- Artefatos de `collectstatic`: `/var/www/feedeliza.com/staticfiles`.

## Rotas principais

- `/` e `/gerar-texto/`: entrada de carrossel.
- `/preview/`: preview do carrossel ativo.
- `/wordpress/posts/`: lista canonica de artigos.
- `/clientes/<id>/publer/`: configuracao de Publer por cliente.
- `/planejamento/`: calendario.
- `/notificacoes/`: caixa de notificacoes.
- `/docs/`: Swagger UI.

## Pontos sensiveis

- `wordpress/views.py`: edicao e publicacao nao podem divergir.
- `carrossel/helpers.py`: compatibilidade entre estado persistido e legado de sessao.
- `publer/views.py`: depende do snapshot correto das imagens.
- `core/settings.py`: runtime e testes usam bancos diferentes por intencao.
