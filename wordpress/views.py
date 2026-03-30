from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.core.paginator import Paginator
from django.views.decorators.http import require_http_methods, require_POST

from clientes.models import Cliente  # ajuste se o import for diferente

from .forms import WPPostForm
from .models import WPPost, WPCategory
from .services import publicar_wp_post, MiniOrangeJWTClient, _detectar_wp_api_base, _parse_wp_token, _safe_str


def _user_can_access_cliente(user, cliente: Cliente) -> bool:
    if not user.is_authenticated:
        return False
    if getattr(user, "is_staff", False):
        return True

    # tenta cobrir cenários comuns (user.cliente / user.cliente_id)
    if hasattr(user, "cliente_id") and user.cliente_id == cliente.id:
        return True
    if hasattr(user, "cliente") and getattr(user, "cliente_id", None) == cliente.id:
        return True

    return False


def _get_cliente_or_404(request, cliente_id: int) -> Cliente:
    cliente = get_object_or_404(Cliente, id=cliente_id)
    if not _user_can_access_cliente(request.user, cliente):
        raise Http404()
    return cliente


@login_required
def wp_post_list(request, cliente_id: int):
    cliente = _get_cliente_or_404(request, cliente_id)

    posts = (
        WPPost.objects
        .filter(cliente=cliente)
        .order_by("-updated_at")
    )

    paginator = Paginator(posts, 20)
    page_number = request.GET.get("page") or 1
    page_obj = paginator.get_page(page_number)
    params = request.GET.copy()
    params.pop("page", None)
    querystring = params.urlencode()

    return render(request, "wordpress/post_list.html", {
        "cliente": cliente,
        "posts": page_obj,
        "page_obj": page_obj,
        "querystring": querystring,
    })


@login_required
def wp_post_create(request, cliente_id: int):
    cliente = _get_cliente_or_404(request, cliente_id)

    if request.method == "POST":
        form = WPPostForm(request.POST, request.FILES, cliente=cliente)
        if form.is_valid():
            obj: WPPost = form.save(commit=False)
            obj.cliente = cliente
            obj.save()
            form.save_m2m()
            messages.success(request, "Post salvo.")
            return redirect("wordpress:post_edit", post_id=obj.id)
        else:
            messages.error(request, "Corrija os erros do formulário.")
    else:
        form = WPPostForm(cliente=cliente)

    return render(request, "wordpress/post_form.html", {
        "cliente": cliente,
        "form": form,
        "obj": None,
        "is_edit": False,
    })


@login_required
def wp_post_edit(request, cliente_id: int, post_id: int):
    cliente = _get_cliente_or_404(request, cliente_id)
    obj = get_object_or_404(
        WPPost.objects.select_related("cliente").prefetch_related("carousel_links__carousel__tipo"),
        id=post_id,
        cliente=cliente,
    )
    carousel_links = obj.carousel_links.select_related("carousel").order_by("-created_at")

    if request.method == "POST":
        form = WPPostForm(request.POST, request.FILES, instance=obj, cliente=cliente)
        if form.is_valid():
            form.save()
            messages.success(request, "Post atualizado.")
            return redirect("wordpress:post_edit", post_id=obj.id)
        else:
            messages.error(request, "Corrija os erros do formulário.")
    else:
        form = WPPostForm(instance=obj, cliente=cliente)

    planning = PlanningItem.get_for_target(obj)

    return render(request, "wordpress/post_form.html", {
        "cliente": cliente,
        "form": form,
        "obj": obj,
        "is_edit": True,
        "carousel_links": carousel_links,
        "can_edit": True,
        "planning": planning,
    })


@login_required
def wp_post_confirm_delete(request, cliente_id: int, post_id: int):
    cliente = _get_cliente_or_404(request, cliente_id)
    obj = get_object_or_404(WPPost, id=post_id, cliente=cliente)

    return render(request, "wordpress/post_confirm_delete.html", {
        "cliente": cliente,
        "obj": obj,
    })


@login_required
@require_POST
def wp_post_delete(request, cliente_id: int, post_id: int):
    cliente = _get_cliente_or_404(request, cliente_id)
    obj = get_object_or_404(WPPost, id=post_id, cliente=cliente)
    obj.delete()
    messages.success(request, "Post excluído.")
    return redirect("wordpress:post_list_legacy", cliente_id=cliente.id)


@login_required
@require_POST
def wp_post_publish(request, cliente_id: int, post_id: int):
    cliente = _get_cliente_or_404(request, cliente_id)
    obj = get_object_or_404(WPPost, id=post_id, cliente=cliente)

    # status pode vir do botão (rascunho/publicar)
    status = _safe_str(request.POST.get("status")) or obj.status
    obj.status = status
    obj.save(update_fields=["status", "updated_at"])

    result = publicar_wp_post(obj)

    if result.ok:
        messages.success(request, f"Publicado com sucesso. WP ID={result.post_id}")
    else:
        messages.error(request, f"Falha ao publicar: {result.error}")

    return redirect("wordpress:post_edit", post_id=obj.id)


@login_required
@require_POST
def wp_sync_categories(request, cliente_id: int):
    """
    Sincroniza categorias do WP para o cache local (WPCategory).
    """
    cliente = _get_cliente_or_404(request, cliente_id)

    wp_site = _safe_str(getattr(cliente, "wordpress_site_url", "") or "")
    token_str = _safe_str(getattr(cliente, "wordpress_token", "") or "")

    if not wp_site or not token_str:
        messages.error(request, "Cliente sem wordpress_site_url ou wordpress_token.")
        return redirect("wordpress:post_list_legacy", cliente_id=cliente.id)

    try:
        user, password = _parse_wp_token(token_str)
        jwt = MiniOrangeJWTClient(wp_site=wp_site, username=user, password=password, timeout=120)
        api_base = _detectar_wp_api_base(jwt)

        page = 1
        created = 0
        updated = 0

        while True:
            r = jwt.request("GET", f"{api_base}/categories", require_auth=True, params={"per_page": 100, "page": page})
            if r.status_code == 400 and "rest_post_invalid_page_number" in (r.text or ""):
                break
            r.raise_for_status()
            items = r.json() if isinstance(r.json(), list) else []
            if not items:
                break

            for c in items:
                if not isinstance(c, dict):
                    continue
                wp_id = c.get("id")
                name = (c.get("name") or "").strip()
                slug = (c.get("slug") or "").strip()
                if not wp_id or not name:
                    continue

                obj, was_created = WPCategory.objects.update_or_create(
                    cliente=cliente,
                    wp_id=int(wp_id),
                    defaults={"name": name, "slug": slug or None},
                )
                if was_created:
                    created += 1
                else:
                    updated += 1

            page += 1

        messages.success(request, f"Categorias sincronizadas. Novas: {created} | Atualizadas: {updated}")
        return redirect("wordpress:post_list_legacy", cliente_id=cliente.id)

    except Exception as e:
        messages.error(request, f"Erro ao sincronizar categorias: {type(e).__name__}: {e}")
        return redirect("wordpress:post_list_legacy", cliente_id=cliente.id)

# wordpress/views.py

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from planejamento.models import PlanningItem

from clientes.models import Cliente
from .services import sync_wp_all


@login_required
def wp_sync_now(request, cliente_id: int):
    cliente = get_object_or_404(Cliente, pk=cliente_id)

    # Se quiser travar por staff:
    # if not request.user.is_staff:
    #     return HttpResponseForbidden("Acesso negado.")

    res = sync_wp_all(cliente)

    if res.ok:
        messages.success(
            request,
            f"Sincronizado com sucesso. Categorias: {res.categories_upserted}, Posts: {res.posts_upserted}."
        )
    else:
        messages.error(request, f"Falha ao sincronizar: {res.error}")

    return redirect("wordpress:post_list_legacy", cliente_id=cliente_id)


from bs4 import BeautifulSoup
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from .models import WPPost


def _html_to_text(html: str) -> str:
    html = (html or "").strip()
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    # preserva quebras minimamente
    text = soup.get_text("\n")
    return "\n".join([ln.strip() for ln in text.splitlines() if ln.strip()])


@login_required
def wp_post_generate_carousel(request, post_id: int, cliente_id: int | None = None):
    """
    Compatível com:
      - /clientes/<cliente_id>/wordpress/posts/<post_id>/carrossel/gerar/
      - /posts/<post_id>/carrossel/gerar/

    Se cliente_id vier, valida se bate com post.cliente_id.
    """
    post_obj = get_object_or_404(WPPost, pk=post_id)

    # se a URL trouxe cliente_id, garante consistência
    if cliente_id is not None and int(post_obj.cliente_id) != int(cliente_id):
        raise Http404("Post não pertence a este cliente.")

    # resolve cliente_id final (para redirects e links)
    cliente_id_final = int(post_obj.cliente_id)

    def _redirect_post_edit():
        if cliente_id is not None:
            return redirect("wordpress:post_edit_legacy", cliente_id=cliente_id_final, post_id=post_id)
        return redirect("wordpress:post_edit", post_id=post_id)

    def _redirect_post_list():
        if cliente_id is not None:
            return redirect("wordpress:post_list_legacy", cliente_id=cliente_id_final)
        return redirect("wordpress:post_list")

    # Redireciona para a tela única do carrossel (home), pré-preenchendo o texto do post.
    texto = (request.POST.get("texto") or "").strip()
    if not texto:
        texto = _html_to_text(post_obj.content or "")

    if not texto:
        messages.error(request, "O artigo está vazio; cole um texto para gerar o carrossel.")

    # Prefill via session para evitar URL gigante
    request.session["carrossel_prefill_text"] = texto
    request.session["carrossel_prefill_post_id"] = post_obj.id
    request.session["active_cliente_id"] = cliente_id_final

    # Prefill de imagem destacada para a tela de criação de post do carrossel.
    # Prioriza URL externa; fallback para upload local no próprio Feedeliza.
    featured_image_url = (getattr(post_obj, "featured_image_url", "") or "").strip()
    if not featured_image_url:
        featured_file = getattr(post_obj, "featured_image", None)
        if featured_file:
            try:
                featured_image_url = request.build_absolute_uri(featured_file.url)
            except Exception:
                featured_image_url = ""

    if featured_image_url:
        request.session["carrossel_prefill_featured_image_url"] = featured_image_url
    else:
        request.session.pop("carrossel_prefill_featured_image_url", None)

    tipo_id = (request.POST.get("tipo_id") or request.GET.get("tipo_id") or "").strip()
    if tipo_id.isdigit():
        request.session["carrossel_prefill_tipo_id"] = int(tipo_id)

    params = {"cliente_id": cliente_id_final, "from_wp": "1"}
    if tipo_id.isdigit():
        params["tipo_id"] = tipo_id

    url = reverse("carrossel:input")
    return redirect(f"{url}?{urlencode(params)}")

from django.apps import apps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import NoReverseMatch

from .forms import WPPostForm, WPPostGlobalCreateForm
from .models import WPPost, WPPostAuditLog  # WPPost deve ter FK cliente
from .services import publicar_wp_post


def _Cliente_models():
    Cliente = apps.get_model("clientes", "Cliente")
    ClienteUser = apps.get_model("clientes", "ClienteUser")
    return Cliente, ClienteUser


def _allowed_clientes_qs(user):
    Cliente, ClienteUser = _Cliente_models()
    base = Cliente.objects.filter(ativo=True).order_by("nome", "id")

    if getattr(user, "is_staff", False):
        return base

    ids = set()
    if hasattr(ClienteUser, "active_cliente_ids_for_user"):
        ids = ClienteUser.active_cliente_ids_for_user(user)
    else:
        ids = set(
            ClienteUser.objects.filter(user=user, ativo=True, cliente__ativo=True).values_list("cliente_id", flat=True)
        )

    return base.filter(id__in=list(ids))


def _user_can_view_cliente(user, cliente_id: int) -> bool:
    if getattr(user, "is_staff", False):
        return True

    _, ClienteUser = _Cliente_models()

    if hasattr(ClienteUser, "user_has_cliente"):
        return ClienteUser.user_has_cliente(user, cliente_id)

    return ClienteUser.objects.filter(user=user, cliente_id=cliente_id, ativo=True, cliente__ativo=True).exists()


def _user_can_edit_cliente(user, cliente_id: int) -> bool:
    if getattr(user, "is_staff", False):
        return True

    _, ClienteUser = _Cliente_models()

    if hasattr(ClienteUser, "user_can_edit_cliente"):
        return ClienteUser.user_can_edit_cliente(user, cliente_id)

    # fallback se não houver helper
    return ClienteUser.objects.filter(
        user=user,
        cliente_id=cliente_id,
        ativo=True,
        cliente__ativo=True,
        role__in=["owner", "editor"],
    ).exists()


def _require_post_access(user, post: WPPost):
    if not _user_can_view_cliente(user, post.cliente_id):
        raise PermissionDenied("Você não tem acesso a este cliente.")


def _post_truncate_for_log(value: str, limit: int = 2000) -> str:
    text = _safe_str(value)
    if len(text) <= limit:
        return text
    return text[:limit] + "…(truncado)"


def _post_log_value(value) -> str:
    if value is None:
        return ""
    if hasattr(value, "all") and callable(value.all):
        try:
            return ", ".join([_safe_str(v) for v in value.all()])
        except Exception:
            return ""
    if isinstance(value, (list, tuple, set)):
        return ", ".join([_safe_str(v) for v in value])
    if hasattr(value, "name"):
        return _safe_str(value.name)
    return _safe_str(value)


def _post_audit_log(
    *,
    post: WPPost,
    user,
    action: str,
    where: str,
    field: str = "",
    old_value: str = "",
    new_value: str = "",
):
    if not post:
        return

    WPPostAuditLog.objects.create(
        post=post,
        user=user if getattr(user, "is_authenticated", False) else None,
        action=action or WPPostAuditLog.ACTION_UPDATE,
        where=(where or "").strip(),
        field=(field or "").strip(),
        old_value=_post_truncate_for_log(old_value),
        new_value=_post_truncate_for_log(new_value),
    )


def _post_log_field_change(
    *,
    post: WPPost,
    user,
    field: str,
    old_value,
    new_value,
    action: str = "",
    where: str = "",
):
    old_txt = _post_log_value(old_value)
    new_txt = _post_log_value(new_value)
    if old_txt == new_txt:
        return
    _post_audit_log(
        post=post,
        user=user,
        action=action or WPPostAuditLog.ACTION_UPDATE,
        where=where or "Formulário",
        field=field,
        old_value=old_txt,
        new_value=new_txt,
    )


def _autofill_wp_post_planning_if_empty(request, post: WPPost) -> tuple[bool, str]:
    """
    Preenche planejamento do post com data/hora atuais quando ainda está vazio.
    Retorna (autofilled, reason).
    """
    if not post or not getattr(post, "id", None):
        return False, "post_not_found"

    cliente = getattr(post, "cliente", None)
    if not cliente:
        return False, "cliente_not_found"

    planning = PlanningItem.get_for_target(post)
    if planning and (planning.planned_date or planning.planned_time):
        return False, "already_planned"

    actor = request.user if getattr(request, "user", None) and request.user.is_authenticated else None
    now = timezone.localtime()
    planned_date = now.date()
    planned_time = now.time().replace(second=0, microsecond=0)

    if planning is None:
        ct = ContentType.objects.get_for_model(post, for_concrete_model=False)
        PlanningItem.objects.create(
            content_type=ct,
            object_id=post.id,
            kind=PlanningItem.KIND_POST,
            cliente=cliente,
            planned_date=planned_date,
            planned_time=planned_time,
            created_by=actor,
            updated_by=actor,
        )
        return True, "created"

    planning.kind = PlanningItem.KIND_POST
    planning.cliente = cliente
    planning.planned_date = planned_date
    planning.planned_time = planned_time
    planning.updated_by = actor
    planning.save(
        update_fields=[
            "kind",
            "cliente",
            "planned_date",
            "planned_time",
            "updated_by",
            "updated_at",
        ]
    )
    return True, "updated"


def _log_post_form_changes(
    *,
    post: WPPost,
    user,
    form,
    old_values: dict,
    old_categories: list,
    action: str = "",
    where: str = "Formulário",
):
    changed_fields = list(getattr(form, "changed_data", []) or [])
    for field in changed_fields:
        if field == "new_category":
            new_val = (form.cleaned_data.get("new_category") or "").strip()
            if new_val:
                _post_log_field_change(
                    post=post,
                    user=user,
                    field="new_category",
                    old_value="",
                    new_value=new_val,
                    action=action,
                    where=where,
                )
            continue

        if field == "categories":
            old_names = [c.name for c in old_categories or []]
            new_names = [c.name for c in post.categories.all()]
            _post_log_field_change(
                post=post,
                user=user,
                field="categories",
                old_value=", ".join(old_names),
                new_value=", ".join(new_names),
                action=action,
                where=where,
            )
            continue

        if field == "featured_image":
            _post_log_field_change(
                post=post,
                user=user,
                field=field,
                old_value=old_values.get("featured_image", ""),
                new_value=getattr(post.featured_image, "name", ""),
                action=action,
                where=where,
            )
            continue

        old_val = old_values.get(field)
        new_val = form.cleaned_data.get(field)
        _post_log_field_change(
            post=post,
            user=user,
            field=field,
            old_value=old_val,
            new_value=new_val,
            action=action,
            where=where,
        )


def _log_post_creation(*, post: WPPost, user, form):
    for field, value in (form.cleaned_data or {}).items():
        if field == "new_category":
            new_val = (value or "").strip()
            if new_val:
                _post_audit_log(
                    post=post,
                    user=user,
                    action=WPPostAuditLog.ACTION_CREATE,
                    where="Criação",
                    field="new_category",
                    old_value="",
                    new_value=new_val,
                )
            continue

        if field == "categories":
            names = [c.name for c in post.categories.all()]
            if names:
                _post_audit_log(
                    post=post,
                    user=user,
                    action=WPPostAuditLog.ACTION_CREATE,
                    where="Criação",
                    field="categories",
                    old_value="",
                    new_value=", ".join(names),
                )
            continue

        if field == "featured_image":
            name = getattr(post.featured_image, "name", "")
            if name:
                _post_audit_log(
                    post=post,
                    user=user,
                    action=WPPostAuditLog.ACTION_CREATE,
                    where="Criação",
                    field="featured_image",
                    old_value="",
                    new_value=name,
                )
            continue

        if value is None or value == "" or value == []:
            continue

        _post_audit_log(
            post=post,
            user=user,
            action=WPPostAuditLog.ACTION_CREATE,
            where="Criação",
            field=field,
            old_value="",
            new_value=_post_log_value(value),
        )


def _capture_post_form_state(post: WPPost, form) -> tuple[dict, list, str, str]:
    old_values: dict = {}
    old_categories = list(post.categories.all())
    old_approval_status = getattr(post, "approval_status", "")
    old_approval_comment = (getattr(post, "approval_comment", "") or "").strip()

    for field in form.fields:
        if field == "new_category":
            continue
        if field == "featured_image":
            old_values[field] = getattr(post.featured_image, "name", "")
            continue
        if hasattr(post, field):
            old_values[field] = getattr(post, field)

    return old_values, old_categories, old_approval_status, old_approval_comment


def _reset_post_approval_after_form_change(
    *,
    post: WPPost,
    user,
    old_status: str,
    old_comment: str,
):
    post.approval_status = WPPost.APPROVAL_PENDING
    post.approval_comment = ""
    post.approval_updated_at = timezone.now()
    post.approval_updated_by = user
    post.save(
        update_fields=[
            "approval_status",
            "approval_comment",
            "approval_updated_at",
            "approval_updated_by",
        ]
    )
    if old_status != WPPost.APPROVAL_PENDING:
        _post_audit_log(
            post=post,
            user=user,
            action=WPPostAuditLog.ACTION_APPROVAL,
            where="Aprovação (auto)",
            field="approval_status",
            old_value=old_status,
            new_value=WPPost.APPROVAL_PENDING,
        )
    if old_comment:
        _post_audit_log(
            post=post,
            user=user,
            action=WPPostAuditLog.ACTION_APPROVAL,
            where="Aprovação (auto)",
            field="approval_comment",
            old_value=old_comment,
            new_value="",
        )


def _save_bound_post_form(
    *,
    request,
    post: WPPost,
    form,
    action: str,
    where: str,
    reset_approval: bool,
):
    old_values, old_categories, old_approval_status, old_approval_comment = _capture_post_form_state(post, form)
    if not form.is_valid():
        return None

    obj = form.save()
    if form.has_changed():
        try:
            _log_post_form_changes(
                post=obj,
                user=request.user,
                form=form,
                old_values=old_values,
                old_categories=old_categories,
                action=action,
                where=where,
            )
        except Exception:
            pass

        if reset_approval:
            _reset_post_approval_after_form_change(
                post=obj,
                user=request.user,
                old_status=old_approval_status,
                old_comment=old_approval_comment,
            )

    return obj


def _build_post_form_context(*, post: WPPost, form, can_edit: bool) -> dict:
    return {
        "form": form,
        "is_edit": True,
        "obj": post,
        "cliente": post.cliente,
        "can_edit": can_edit,
        "carousel_links": post.carousel_links.select_related("carousel__tipo").order_by("-created_at"),
        "approval_choices": getattr(WPPost, "APPROVAL_CHOICES", []),
        "planning": PlanningItem.get_for_target(post),
    }


def _request_has_post_form_payload(request) -> bool:
    field_names = set(getattr(WPPostForm, "base_fields", {}).keys())
    return any(name in request.POST or name in request.FILES for name in field_names)


def _set_post_approval(post: WPPost, status: str, comment: str, user) -> tuple[bool, str]:
    allowed = {s for (s, _) in getattr(WPPost, "APPROVAL_CHOICES", [])}
    if status not in allowed:
        return False, "Status de aprovação inválido."

    old_status = getattr(post, "approval_status", "")
    old_comment = (getattr(post, "approval_comment", "") or "").strip()

    comment = (comment or "").strip()
    if status == WPPost.APPROVAL_REDO and not comment:
        return False, "Comentário é obrigatório para o status 'refazer'."

    if status in (WPPost.APPROVAL_APPROVED, WPPost.APPROVAL_PENDING):
        comment = ""

    post.approval_status = status
    new_comment = comment if status in (WPPost.APPROVAL_REJECTED, WPPost.APPROVAL_REDO) else ""
    post.approval_comment = new_comment
    post.approval_updated_at = timezone.now()
    post.approval_updated_by = user if getattr(user, "is_authenticated", False) else None
    post.save(
        update_fields=[
            "approval_status",
            "approval_comment",
            "approval_updated_at",
            "approval_updated_by",
        ]
    )
    if old_status != status:
        _post_audit_log(
            post=post,
            user=user,
            action=WPPostAuditLog.ACTION_APPROVAL,
            where="Aprovação",
            field="approval_status",
            old_value=old_status,
            new_value=status,
        )
    if old_comment != new_comment:
        _post_audit_log(
            post=post,
            user=user,
            action=WPPostAuditLog.ACTION_APPROVAL,
            where="Aprovação",
            field="approval_comment",
            old_value=old_comment,
            new_value=new_comment,
        )
    return True, ""


@login_required
def wp_post_list_all(request):
    clientes_qs = _allowed_clientes_qs(request.user)
    allowed_ids = set(clientes_qs.values_list("id", flat=True))

    if not request.user.is_staff and not allowed_ids:
        # usuário sem vínculos
        return render(
            request,
            "wordpress/post_list.html",
            {
                "posts": [],
                "clientes": [],
                "selected_cliente_id": None,
                "q": "",
                "editable_cliente_ids": set(),
                "selected_status": "",
                "status_choices": getattr(WPPost, "STATUS_CHOICES", []),
                "selected_approval": "",
                "approval_choices": getattr(WPPost, "APPROVAL_CHOICES", []),
            },
        )

    q = (request.GET.get("q") or "").strip()
    raw_cliente_id = (request.GET.get("cliente_id") or "").strip()
    selected_cliente_id = int(raw_cliente_id) if raw_cliente_id.isdigit() else None
    raw_status = (request.GET.get("status") or "").strip()
    allowed_statuses = {s for (s, _) in getattr(WPPost, "STATUS_CHOICES", [])}
    selected_status = raw_status if raw_status in allowed_statuses else ""
    raw_approval = (request.GET.get("approval") or "").strip()
    allowed_approvals = {s for (s, _) in getattr(WPPost, "APPROVAL_CHOICES", [])}
    selected_approval = raw_approval if raw_approval in allowed_approvals else ""

    posts = WPPost.objects.select_related("cliente").all()

    if not request.user.is_staff:
        posts = posts.filter(cliente_id__in=list(allowed_ids))

    if selected_cliente_id:
        if not request.user.is_staff and selected_cliente_id not in allowed_ids:
            raise PermissionDenied("Você não tem acesso a este cliente.")
        posts = posts.filter(cliente_id=selected_cliente_id)

    if q:
        posts = posts.filter(Q(title__icontains=q) | Q(content__icontains=q) | Q(excerpt__icontains=q))

    if selected_status:
        posts = posts.filter(status=selected_status)

    if selected_approval:
        posts = posts.filter(approval_status=selected_approval)

    # ordenação defensiva
    field_names = {f.name for f in WPPost._meta.get_fields()}
    if "updated_at" in field_names:
        posts = posts.order_by("-updated_at", "-id")
    elif "created_at" in field_names:
        posts = posts.order_by("-created_at", "-id")
    else:
        posts = posts.order_by("-id")

    # para controlar botões (publish/excluir) por permissão
    editable_cliente_ids = set()
    if request.user.is_staff:
        editable_cliente_ids = set(clientes_qs.values_list("id", flat=True))
    else:
        # só owner/editor
        _, ClienteUser = _Cliente_models()
        editable_cliente_ids = set(
            ClienteUser.objects.filter(
                user=request.user,
                ativo=True,
                cliente__ativo=True,
                role__in=["owner", "editor"],
            ).values_list("cliente_id", flat=True)
        )

    paginator = Paginator(posts, 20)
    page_number = request.GET.get("page") or 1
    page_obj = paginator.get_page(page_number)
    params = request.GET.copy()
    params.pop("page", None)
    querystring = params.urlencode()

    return render(
        request,
        "wordpress/post_list.html",
        {
            "posts": page_obj,
            "page_obj": page_obj,
            "querystring": querystring,
            "clientes": list(clientes_qs),
            "selected_cliente_id": selected_cliente_id,
            "q": q,
            "editable_cliente_ids": editable_cliente_ids,
            "selected_status": selected_status,
            "status_choices": getattr(WPPost, "STATUS_CHOICES", []),
            "selected_approval": selected_approval,
            "approval_choices": getattr(WPPost, "APPROVAL_CHOICES", []),
        },
    )


@login_required
@require_POST
def wp_post_bulk_delete(request):
    ids = [int(x) for x in request.POST.getlist("ids") if str(x).isdigit()]
    return_qs = (request.POST.get("return_qs") or "").strip()

    url = reverse("wordpress:post_list")
    if return_qs:
        url = f"{url}?{return_qs}"

    if not ids:
        messages.warning(request, "Selecione ao menos um post para excluir.")
        return redirect(url)

    qs = WPPost.objects.filter(id__in=ids)

    if not request.user.is_staff:
        _, ClienteUser = _Cliente_models()
        editable_cliente_ids = set(
            ClienteUser.objects.filter(
                user=request.user,
                ativo=True,
                cliente__ativo=True,
                role__in=["owner", "editor"],
            ).values_list("cliente_id", flat=True)
        )
        qs = qs.filter(cliente_id__in=list(editable_cliente_ids))

    total = qs.count()
    if total == 0:
        messages.warning(request, "Nenhum post selecionado pôde ser excluído (permissões ou filtros).")
        return redirect(url)

    qs.delete()
    messages.success(request, f"{total} post(s) excluído(s) com sucesso.")
    return redirect(url)


@login_required
@require_POST
def wp_post_bulk_approval(request):
    action = (request.POST.get("approval_status") or "").strip()
    comment = request.POST.get("comment") or ""
    ids = [int(x) for x in request.POST.getlist("ids") if str(x).isdigit()]
    return_qs = (request.POST.get("return_qs") or "").strip()

    url = reverse("wordpress:post_list")
    if return_qs:
        url = f"{url}?{return_qs}"

    if not ids:
        messages.warning(request, "Selecione ao menos um post para aprovar/rejeitar/refazer.")
        return redirect(url)

    allowed = {s for (s, _) in getattr(WPPost, "APPROVAL_CHOICES", [])}
    if action not in allowed:
        messages.error(request, "Selecione um status de aprovação válido.")
        return redirect(url)

    if action == WPPost.APPROVAL_REDO and not comment.strip():
        messages.error(request, "Comentário é obrigatório para o status 'refazer'.")
        return redirect(url)

    qs = WPPost.objects.filter(id__in=ids)

    if not request.user.is_staff:
        _, ClienteUser = _Cliente_models()
        editable_cliente_ids = set(
            ClienteUser.objects.filter(
                user=request.user,
                ativo=True,
                cliente__ativo=True,
                role__in=["owner", "editor"],
            ).values_list("cliente_id", flat=True)
        )
        qs = qs.filter(cliente_id__in=list(editable_cliente_ids))

    items_before = list(qs.only("id", "approval_status", "approval_comment"))
    total = len(items_before)
    if total == 0:
        messages.warning(request, "Nenhum post selecionado pôde ser atualizado (permissões ou filtros).")
        return redirect(url)

    now = timezone.now()
    comment_clean = comment.strip()
    if action in (WPPost.APPROVAL_APPROVED, WPPost.APPROVAL_PENDING):
        comment_clean = ""
    new_comment = comment_clean if action in (WPPost.APPROVAL_REJECTED, WPPost.APPROVAL_REDO) else ""

    qs.update(
        approval_status=action,
        approval_comment=new_comment,
        approval_updated_at=now,
        approval_updated_by_id=request.user.id if request.user.is_authenticated else None,
    )

    for post in items_before:
        old_status = (getattr(post, "approval_status", "") or "").strip()
        old_comment = (getattr(post, "approval_comment", "") or "").strip()
        if old_status != action:
            _post_audit_log(
                post=post,
                user=request.user,
                action=WPPostAuditLog.ACTION_APPROVAL,
                where="Aprovação (lote)",
                field="approval_status",
                old_value=old_status,
                new_value=action,
            )
        if old_comment != new_comment:
            _post_audit_log(
                post=post,
                user=request.user,
                action=WPPostAuditLog.ACTION_APPROVAL,
                where="Aprovação (lote)",
                field="approval_comment",
                old_value=old_comment,
                new_value=new_comment,
            )

    messages.success(request, f"{total} post(s) atualizados para '{action}'.")
    return redirect(url)


@login_required
def wp_post_create_any(request):
    clientes_qs = _allowed_clientes_qs(request.user)

    if not request.user.is_staff and not clientes_qs.exists():
        raise PermissionDenied("Você não possui clientes vinculados para criar posts.")

    # opcional: pré-selecionar cliente via GET ?cliente_id=
    initial = {}
    raw_cliente_id = (request.GET.get("cliente_id") or "").strip()
    if raw_cliente_id.isdigit():
        cid = int(raw_cliente_id)
        if request.user.is_staff or clientes_qs.filter(id=cid).exists():
            initial["cliente"] = cid

    if request.method == "POST":
        form = WPPostGlobalCreateForm(request.POST, request.FILES, cliente_queryset=clientes_qs)
        if form.is_valid():
            post = form.save()
            try:
                _log_post_creation(post=post, user=request.user, form=form)
            except Exception:
                pass
            messages.success(request, "Post criado com sucesso.")
            return redirect("wordpress:post_edit", post_id=post.id)
        messages.error(request, "Corrija os campos indicados e tente novamente.")
    else:
        form = WPPostGlobalCreateForm(cliente_queryset=clientes_qs, initial=initial)

    return render(
        request,
        "wordpress/post_form.html",
        {
            "form": form,
            "is_edit": False,
            "obj": None,
            "cliente": None,
        },
    )


@login_required
def wp_post_edit_any(request, post_id: int):
    post = get_object_or_404(
        WPPost.objects.select_related("cliente").prefetch_related("carousel_links__carousel__tipo"),
        pk=post_id,
    )
    _require_post_access(request.user, post)

    can_edit = _user_can_edit_cliente(request.user, post.cliente_id)

    if request.method == "POST":
        if not can_edit:
            raise PermissionDenied("Você não tem permissão para editar posts deste cliente.")
        form = WPPostForm(request.POST, request.FILES, instance=post, cliente=post.cliente)
        obj = _save_bound_post_form(
            request=request,
            post=post,
            form=form,
            action=WPPostAuditLog.ACTION_UPDATE,
            where="Formulário",
            reset_approval=True,
        )
        if obj is not None:
            messages.success(request, "Post atualizado.")
            return redirect("wordpress:post_edit", post_id=post.id)
        messages.error(request, "Corrija os erros do formulário.")
    else:
        form = WPPostForm(instance=post, cliente=post.cliente)

    return render(
        request,
        "wordpress/post_form.html",
        _build_post_form_context(post=post, form=form, can_edit=can_edit),
    )


@login_required
@require_POST
def wp_post_set_approval(request, post_id: int):
    post = get_object_or_404(WPPost.objects.select_related("cliente"), pk=post_id)
    _require_post_access(request.user, post)

    if not _user_can_edit_cliente(request.user, post.cliente_id):
        raise PermissionDenied("Você não tem permissão para aprovar posts deste cliente.")

    status = (request.POST.get("approval_status") or "").strip()
    comment = request.POST.get("comment") or ""
    ok, err = _set_post_approval(post, status, comment, request.user)
    if not ok:
        messages.error(request, err)
    else:
        messages.success(request, "Status de aprovação atualizado.")

    return redirect("wordpress:post_edit", post_id=post.id)


@login_required
def wp_post_confirm_delete_any(request, post_id: int):
    post = get_object_or_404(WPPost.objects.select_related("cliente"), pk=post_id)
    _require_post_access(request.user, post)

    if not _user_can_edit_cliente(request.user, post.cliente_id):
        raise PermissionDenied("Você não tem permissão para excluir posts deste cliente.")

    return render(request, "wordpress/post_confirm_delete.html", {"obj": post, "cliente": post.cliente})


@login_required
def wp_post_delete_any(request, post_id: int):
    if request.method != "POST":
        raise PermissionDenied("Método inválido.")

    post = get_object_or_404(WPPost.objects.select_related("cliente"), pk=post_id)
    _require_post_access(request.user, post)

    if not _user_can_edit_cliente(request.user, post.cliente_id):
        raise PermissionDenied("Você não tem permissão para excluir posts deste cliente.")

    title = post.title
    post.delete()
    messages.success(request, f"Post “{title}” excluído.")
    return redirect("wordpress:post_list")


@login_required
def wp_post_publish_any(request, post_id: int):
    if request.method != "POST":
        raise PermissionDenied("Método inválido.")

    post = get_object_or_404(WPPost.objects.select_related("cliente"), pk=post_id)
    _require_post_access(request.user, post)

    if not _user_can_edit_cliente(request.user, post.cliente_id):
        raise PermissionDenied("Você não tem permissão para publicar posts deste cliente.")

    def _snapshot(p: WPPost) -> dict:
        return {
            "status": p.status,
            "wp_post_id": p.wp_post_id,
            "wp_link": p.wp_link,
            "last_error": p.last_error,
            "last_published_at": p.last_published_at,
            "wp_api_base": p.wp_api_base,
            "wp_jwt_prefix": p.wp_jwt_prefix,
        }

    if _request_has_post_form_payload(request):
        publish_data = request.POST.copy()
        publish_data["status"] = "publish"
        form = WPPostForm(publish_data, request.FILES, instance=post, cliente=post.cliente)
        obj = _save_bound_post_form(
            request=request,
            post=post,
            form=form,
            action=WPPostAuditLog.ACTION_UPDATE,
            where="Formulário (publicar)",
            reset_approval=False,
        )
        if obj is None:
            messages.error(request, "Corrija os erros do formulário antes de publicar.")
            return render(
                request,
                "wordpress/post_form.html",
                _build_post_form_context(post=post, form=form, can_edit=True),
                status=400,
            )
        post = obj

    before = _snapshot(post)

    # Publicação forçada: "Publicar agora" sempre envia como publicado.
    if post.status != "publish":
        post.status = "publish"
        post.save(update_fields=["status", "updated_at"])

    res = publicar_wp_post(post)
    post.refresh_from_db()
    after = _snapshot(post)
    for field, old_val in before.items():
        new_val = after.get(field)
        _post_log_field_change(
            post=post,
            user=request.user,
            field=field,
            old_value=old_val,
            new_value=new_val,
            action=WPPostAuditLog.ACTION_PUBLISH,
            where="Publicação",
        )

    planning_autofilled = False
    planning_autofill_reason = "skipped"
    if res.ok:
        try:
            planning_autofilled, planning_autofill_reason = _autofill_wp_post_planning_if_empty(request, post)
        except Exception as exc:
            planning_autofill_reason = f"error:{exc.__class__.__name__}"

        msg = "Publicado no WordPress com sucesso."
        if planning_autofilled:
            msg += " Planejamento preenchido automaticamente com data/hora atuais."
        messages.success(request, msg)
    else:
        messages.error(request, f"Erro ao publicar no WordPress: {res.error}")

    return redirect("wordpress:post_edit", post_id=post.id)


@login_required
def wp_post_logs(request, post_id: int):
    post = get_object_or_404(WPPost.objects.select_related("cliente"), pk=post_id)
    _require_post_access(request.user, post)

    qs = (
        WPPostAuditLog.objects.filter(post=post)
        .select_related("user")
        .order_by("-created_at", "-id")
    )

    paginator = Paginator(qs, 200)
    page_number = request.GET.get("page") or 1
    logs_page = paginator.get_page(page_number)

    return render(
        request,
        "wordpress/post_logs.html",
        {
            "post_obj": post,
            "logs_page": logs_page,
        },
    )


# ===== WRAPPERS LEGADOS (REDIRECT) =====

@login_required
def wp_post_list_legacy(request, cliente_id: int):
    # redireciona para painel único com filtro opcional
    return redirect(f"/wordpress/posts/?cliente_id={cliente_id}")


@login_required
def wp_post_create_legacy(request, cliente_id: int):
    return redirect(f"/wordpress/posts/novo/?cliente_id={cliente_id}")


@login_required
def wp_post_edit_legacy(request, cliente_id: int, post_id: int):
    return redirect("wordpress:post_edit", post_id=post_id)


@login_required
def wp_post_confirm_delete_legacy(request, cliente_id: int, post_id: int):
    return redirect("wordpress:post_confirm_delete", post_id=post_id)


@login_required
def wp_post_delete_legacy(request, cliente_id: int, post_id: int):
    return redirect("wordpress:post_delete", post_id=post_id)


@login_required
def wp_post_publish_legacy(request, cliente_id: int, post_id: int):
    return redirect("wordpress:post_publish", post_id=post_id)
