# Plano: Migracao do Shell UI Feedeliza <- Jurisroad

## Objetivo

Trazer para o Feedeliza a estrutura de layout que funciona bem no Jurisroad:

- sidebar esquerda consistente;
- header sticky com slots claros;
- hero de pagina reutilizavel;
- uma unica base oficial para todo o backoffice.

O objetivo nao e clonar a identidade visual do Jurisroad. O alvo e portar a arquitetura do layout e adaptar os tokens visuais para a marca do Feedeliza.

## Estado atual

Levantamento feito em `2026-03-24`:

- o shell efetivamente usado no Feedeliza hoje e `carrossel/base.html`;
- `carrossel/base.html` e usado por 36 templates ativos de `carrossel`, `wordpress`, `clientes`, `planejamento`, `publer`, `notificacoes` e autenticacao;
- `templates/base.html` esta legado e nao e a base ativa das telas do projeto;
- o Feedeliza ainda mistura shell global, dashboard custom e blocos de pagina sem um contrato unico de `hero`;
- no Jurisroad, o padrao `jr-page-hero` aparece em dezenas de telas e opera como contrato reutilizavel de pagina.

## Decisoes fixas deste plano

- O Feedeliza passara a ter uma unica base oficial compartilhada.
- A base oficial nao deve morar dentro do app `carrossel`.
- O caminho alvo da base oficial sera `templates/layout/base.html`.
- `carrossel/base.html` podera existir temporariamente apenas como camada de compatibilidade.
- Recursos avancados do Jurisroad ficam fora desta primeira entrega:
  - rightbar complexa;
  - busca expansivel no header;
  - automacoes JS mais sofisticadas para heroes e formularios;
  - drawers e modos extras do shell.

## Arquitetura alvo

### Base oficial

Criar `templates/layout/base.html` como shell compartilhado do projeto.

Responsabilidades:

- carregar assets globais de layout;
- renderizar sidebar, header e main content;
- expor blocos estaveis para paginas filhas;
- concentrar responsividade do shell.

### Partials compartilhados

Criar os seguintes partials:

- `templates/layout/partials/sidebar.html`
- `templates/layout/partials/header.html`
- `templates/layout/partials/page_hero.html`

Opcional na segunda etapa:

- `templates/layout/partials/hero_navbar.html`

### Assets compartilhados

Extrair CSS inline da base atual para arquivos estaticos dedicados:

- `static/layout/feedeliza-shell.css`
- `static/layout/feedeliza-hero.css`

Se houver JS minimo de shell:

- `static/layout/feedeliza-shell.js`

### Contrato minimo da base

`templates/layout/base.html` deve expor pelo menos estes blocos:

- `title`
- `extra_head`
- `body_class`
- `header_title`
- `header_actions`
- `page_hero`
- `content`
- `extra_js`

Se surgir necessidade real durante a implementacao, adicionar:

- `sidebar_extra`
- `pre_content`
- `post_content`

## Principios de implementacao

- Primeiro consolidar a infraestrutura do shell, depois migrar telas.
- Primeiro portar estrutura, depois refinar visual.
- Evitar mudar regras de negocio junto com layout.
- Nao duplicar CSS por tela para resolver problemas do shell.
- Hero deve virar componente compartilhado, nao bloco copiado.
- O dashboard atual pode manter variacoes visuais proprias, mas sobre o mesmo shell.

## Fases de execucao

### Fase 0: Preparacao e baseline

Objetivo:

- congelar a decisao arquitetural e preparar a migracao sem trocar comportamento.

Tarefas:

- confirmar `templates/layout/base.html` como caminho oficial;
- listar todos os templates que hoje estendem `carrossel/base.html`;
- separar o que e shell, o que e hero e o que e CSS de pagina;
- definir tokens visuais Feedeliza para sidebar, header e hero.

Saidas esperadas:

- este plano aprovado;
- inventario das telas de rollout;
- sem alteracao funcional ainda.

### Fase 1: Criar a base oficial compartilhada

Objetivo:

- tirar a base global de dentro do app `carrossel`.

Tarefas:

- criar `templates/layout/base.html` a partir da estrutura boa de `carrossel/base.html`;
- mover markup da sidebar e do header para partials;
- extrair CSS inline para `static/layout/feedeliza-shell.css`;
- manter `carrossel/base.html` como shim temporario:
  - ele deve apenas estender `layout/base.html`;
  - nao deve continuar sendo o ponto principal de manutencao.

Critério de aceite:

- nenhuma tela muda visualmente de forma relevante;
- todas as telas que ja funcionavam continuam renderizando;
- o shell deixa de depender de CSS inline gigante.

### Fase 2: Portar a estrutura sidebar + header do Jurisroad

Objetivo:

- aproximar a navegacao do Feedeliza do Jurisroad sem copiar a identidade visual.

Tarefas:

- remodelar a sidebar usando o padrao do Jurisroad:
  - secoes nomeadas;
  - estado colapsado/expandido;
  - item ativo previsivel;
  - branding consistente;
- remodelar o header:
  - topo sticky;
  - slots claros para titulo e acoes;
  - notificacoes e menu do usuario preservados;
- padronizar espacamento do main content.

Critério de aceite:

- shell consistente em desktop e mobile;
- navegacao principal funcional em:
  - dashboard;
  - planejamento;
  - lista de posts;
  - lista de artigos.

### Fase 3: Criar o sistema de hero reutilizavel

Objetivo:

- substituir heroes ad hoc por um contrato unico.

Tarefas:

- criar um componente compartilhado `fd-page-hero`;
- suportar duas variantes:
  - hero simples com titulo + descricao + acoes;
  - hero com navegacao secundaria;
- extrair estilos para `static/layout/feedeliza-hero.css`;
- definir semantica padrao para:
  - titulo;
  - subtitulo;
  - metadados;
  - acoes;
  - navegacao secundaria.

Critério de aceite:

- `home.html` e `calendar.html` usam o novo hero;
- o hero nao depende de CSS local copiado;
- o componente funciona com e sem navbar secundaria.

### Fase 4: Rollout por modulos

Objetivo:

- migrar telas em lotes pequenos e verificaveis.

Lote A:

- `carrossel/home.html`
- `planejamento/calendar.html`

Lote B:

- `carrossel/lista.html`
- `carrossel/input.html`
- `carrossel/preview.html`

Lote C:

- `wordpress/post_list.html`
- `wordpress/post_form.html`
- `wordpress/post_logs.html`
- `wordpress/select_cliente.html`

Lote D:

- `clientes/*`
- `publer/cliente_config.html`
- `notificacoes/notification_list.html`
- `registration/login.html`
- `registration/logged_out.html`

Critério de aceite:

- cada lote deve terminar com smoke test visual antes do proximo;
- nenhuma tela migrada deve reintroduzir header ou hero local paralelo;
- classes antigas do shell devem diminuir a cada lote.

### Fase 5: Limpeza e consolidacao

Objetivo:

- fechar a migracao e remover a ambiguidade arquitetural.

Tarefas:

- migrar todos os `{% extends "carrossel/base.html" %}` para `{% extends "layout/base.html" %}`;
- reduzir `carrossel/base.html` a um alias minimo ou removelo se nao houver dependentes;
- congelar `templates/base.html` legado e, se seguro, removelo do projeto;
- apagar CSS duplicado que so existia para sustentar o shell antigo;
- documentar contrato final do shell.

Critério de aceite:

- uma unica base oficial compartilhada;
- nenhuma tela ativa depende do shell legado;
- docs atualizadas para manutencao futura.

## Ordem recomendada de implementacao

1. Fase 1
2. Fase 2
3. Fase 3
4. Fase 4 em lotes A, B, C e D
5. Fase 5

Nao inverter esta ordem. Se o hero for migrado antes do shell, o projeto vai acumular CSS duplicado e ajustes locais.

## Riscos principais

### Risco 1: manter duas bases oficiais

Se `carrossel/base.html` continuar sendo tratada como base real enquanto `layout/base.html` nasce, a manutencao vai se dividir de novo.

Mitigacao:

- definir `layout/base.html` como unica fonte de verdade logo no inicio;
- tratar `carrossel/base.html` apenas como shim temporario.

### Risco 2: copiar visual sem copiar contrato

Se o time copiar apenas classes do Jurisroad, sem adotar a mesma organizacao de blocos e partials, o resultado sera fragil.

Mitigacao:

- portar primeiro a estrutura de template;
- so depois ajustar tokens visuais.

### Risco 3: misturar redesign com regras de negocio

Paginas como `wordpress/post_form.html` e `carrossel/preview.html` tem fluxo sensivel.

Mitigacao:

- limitar mudancas iniciais a shell, hero e composicao;
- evitar alterar formularios e JS de negocio na mesma etapa.

### Risco 4: dashboard continuar excecao estrutural

Hoje o dashboard usa `dash-hero` e CSS proprio.

Mitigacao:

- permitir visual proprio;
- impedir contrato estrutural proprio;
- dashboard deve usar o mesmo shell e o mesmo componente-base de hero.

## Validacao recomendada por fase

- abrir desktop em largura ampla;
- abrir mobile com sidebar offcanvas;
- validar usuario staff e nao staff;
- validar usuario autenticado e pagina de login/logout;
- validar pagina com e sem notificacoes;
- validar paginas com acoes longas no hero;
- validar pagina com lista, formulario e detalhes.

## Entregas de documentacao apos a implementacao

Quando a migracao terminar, criar:

- `docs/contracts/template-shell.md`
- `docs/contracts/page-hero.md`
- `docs/contracts/navigation.md`

Esses contratos devem documentar o estado final implementado, nao o plano.
