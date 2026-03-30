# Contrato de UI do Shell

## Objetivo

Fixar o padrao visual estrutural do backoffice do Feedeliza para evitar regressao de layout.

## Shell base

- `templates/layout/base.html` e a unica base oficial do backoffice.
- `fd-header` deve ocupar toda a largura util do painel principal.
- `fd-header` nao deve usar sombra.
- `fd-main-content` nao deve criar moldura externa ao redor do hero.

## Hero de pagina

- `fd-page-hero` deve encostar no topo e nas laterais do `main` util.
- `fd-page-hero` nao deve usar `box-shadow`.
- `fd-page-hero` e seus cards internos devem usar cantos retos.
- o hero deve permanecer horizontal em notebook/desktop e so empilhar quando a largura util realmente nao comportar duas colunas.
- a coluna lateral do hero deve quebrar para baixo em larguras medias antes de estourar o layout.
- `fd-hero-actions` deve aceitar empilhamento responsivo e ocupar a largura disponivel.

## Paginas com dashboard

- wrappers de dashboard devem usar `container-fluid px-0 ... dash-root`, nao `container` centralizado.
- `dash-root` nao deve desenhar fundos decorativos via pseudo-elemento.
- dashboards devem redistribuir cards conforme a largura disponivel, evitando empilhar cedo demais em monitores grandes.
- superficies de dashboard (`dash-filter`, `dash-kpi`, `dash-single`, `dash-single-panel`, `dash-analytics`, `dash-panel`, `dash-chart-card`) devem ser flat:
  - sem sombra;
  - com cantos retos;
  - com separacao por borda, nao por elevacao.

## Regra de manutencao

- nao reintroduzir `box-shadow` ou `border-radius` em shell, hero e containers principais de dashboard sem decisao explicita.
- se uma tela nova precisar destaque visual, usar contraste de cor, borda ou espacamento, nao elevacao.
