# Manutencao por IA

## Objetivo

Este documento existe para reduzir inferencia implicita. Antes de alterar o projeto, trate os itens abaixo como invariantes operacionais.

## Checklist antes de editar

1. Rode `./.venv/bin/python manage.py check`.
2. Leia o fluxo inteiro do app afetado; evite corrigir so a view final.
3. Verifique se o estado vem de banco, sessao ou servico externo.
4. Confirme se existe auditoria ou aprovacao associada ao fluxo.
5. Se mexer em publicacao, valide tambem planejamento e notificacoes.
6. Se mexer em Python, templates ou assets estaticos, execute o fluxo oficial de homologacao: `bash scripts/restart_feedeliza.sh --target hml`.

## Invariantes importantes

- `WPPost` deve persistir o payload do formulario antes de publicar.
- `CarouselPage.index == 0` representa a capa.
- O snapshot oficial de imagens do Placid mora em `Carousel.raw_json["_placid_images"]`.
- A sessao `placid_images_by_carousel` existe apenas para compatibilidade.
- `ClienteUser` e a base de autorizacao para quase tudo fora de staff.
- `collectstatic` nao deve gravar dentro de `/var/www/feedeliza.com/static`.
- shell, hero e dashboards principais seguem o contrato flat em `docs/contracts/ui-shell.md`.

## Como alterar com seguranca

### Fluxos de formulario

- Prefira helper compartilhado quando dois endpoints manipulam o mesmo formulario.
- Se um botao usa `formaction`, confirme se a view de destino consegue persistir o mesmo payload.
- Nao introduza dependencia nova de sessao onde ja existe modelo persistido.

### Fluxos de carrossel

- Use `page_id` como identificador principal quando houver multiplas abas ou reorder.
- Preserve fallback de templates por tipo para nao quebrar payloads antigos.
- Se tocar nas miniaturas do Placid, garanta compatibilidade com preview e Publer.

### Integracoes externas

- Trate Publer, WordPress e Placid como servicos parciais ou falhos.
- Sempre capture contexto de debug suficiente para suporte.
- Quando adicionar campo novo em payload externo, mantenha fallback defensivo.

## Comandos recomendados

```bash
./.venv/bin/python manage.py check
./.venv/bin/python manage.py test wordpress.tests carrossel.tests publer.tests
./.venv/bin/python manage.py test
bash scripts/restart_feedeliza.sh --target hml
```

## Convencoes do projeto

- Views canonicas ficam nas rotas globais (`/wordpress/posts/...`).
- Rotas legadas normalmente redirecionam para as canonicas.
- Auditoria e obrigatoria nos fluxos criticos de conteudo.
- Comentarios devem explicar regra de negocio, nao o obvio.

## Hotspots conhecidos

- `wordpress/templates/wordpress/post_form.html`: editor HTML com sanitizacao propria.
- `wordpress/views.py`: aprovacao, logs e publicacao estao acoplados.
- `carrossel/views.py`: arquivo grande; evitar duplicar helpers que ja existem em `carrossel/helpers.py`.
- `publer/views.py`: resolucao de workspace/account e fallback de link.
- `core/settings.py`: contem defaults operacionais e switches de teste.

## Quando abrir uma tarefa nova

Inclua sempre:

- app(s) afetado(s);
- fluxo de entrada e saida;
- estado persistido que muda;
- servico externo envolvido;
- criterio de validacao observavel.
