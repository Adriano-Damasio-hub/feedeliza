from django.contrib import messages
from django.contrib.auth.decorators import user_passes_test
from django.db.models import Count, Q
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render

from .forms import (
    ClienteForm,
    ClienteUserAddForm,
    ClienteUserRoleForm,
    ClienteUserToggleActiveForm,
    SiteUserCreateForm,
)

from .models import Cliente, ClienteUser


def staff_required(view_func):
    return user_passes_test(
        lambda u: u.is_authenticated and u.is_staff,
        login_url="login",
    )(view_func)


@staff_required
def cliente_lista(request):
    q = (request.GET.get("q") or "").strip()
    status = (request.GET.get("status") or "").strip()  # ativos / inativos / ""

    qs = Cliente.objects.all().annotate(user_count=Count("memberships", distinct=True))

    if q:
        qs = qs.filter(Q(nome__icontains=q) | Q(slug__icontains=q) | Q(documento__icontains=q))

    if status == "ativos":
        qs = qs.filter(ativo=True)
    elif status == "inativos":
        qs = qs.filter(ativo=False)

    qs = qs.order_by("nome", "id")

    paginator = Paginator(qs, 20)
    page_number = request.GET.get("page") or 1
    page_obj = paginator.get_page(page_number)
    params = request.GET.copy()
    params.pop("page", None)
    querystring = params.urlencode()

    return render(
        request,
        "clientes/clientes_lista.html",
        {
            "clientes": page_obj,
            "page_obj": page_obj,
            "querystring": querystring,
            "q": q,
            "selected_status": status,
        },
    )


@staff_required
def cliente_criar(request):
    if request.method == "POST":
        form = ClienteForm(request.POST)
        if form.is_valid():
            obj = form.save()
            messages.success(request, "Cliente criado com sucesso.")
            return redirect("clientes:editar", pk=obj.pk)
        messages.error(request, "Corrija os campos indicados e tente novamente.")
    else:
        form = ClienteForm()

    return render(
        request,
        "clientes/cliente_form.html",
        {
            "form": form,
            "is_edit": False,
            "obj": None,
        },
    )


@staff_required
def cliente_editar(request, pk: int):
    obj = get_object_or_404(Cliente, pk=pk)

    if request.method == "POST":
        form = ClienteForm(request.POST, request.FILES, instance=obj)
        if form.is_valid():
            form.save()
            messages.success(request, "Cliente atualizado.")
            return redirect("clientes:editar", pk=obj.pk)
        else:
            messages.error(request, "Corrija os erros do formulário.")
    else:
        form = ClienteForm(instance=obj)

    return render(request, "clientes/cliente_form.html", {
        "form": form,
        "is_edit": True,
        "obj": obj,

        # padronização para o base.html/menu
        "cliente": obj,
        "active_cliente": str(obj),
        "active_cliente_id": obj.id,
    })

@staff_required
def cliente_confirm_delete(request, pk: int):
    obj = get_object_or_404(Cliente, pk=pk)
    return render(request, "clientes/cliente_confirm_delete.html", {"obj": obj})


@staff_required
def cliente_delete(request, pk: int):
    if request.method != "POST":
        raise Http404()

    obj = get_object_or_404(Cliente, pk=pk)
    nome = obj.nome
    obj.delete()
    messages.success(request, f"Cliente “{nome}” excluído com sucesso.")
    return redirect("clientes:lista")


@staff_required
def cliente_usuarios(request, pk: int):
    cliente = get_object_or_404(Cliente, pk=pk)

    if request.method == "POST":
        action = (request.POST.get("action") or "").strip()

        if action == "add":
            add_form = ClienteUserAddForm(request.POST, cliente=cliente)
            if add_form.is_valid():
                user = add_form.cleaned_data["user"]
                role = add_form.cleaned_data["role"]
                ativo = bool(add_form.cleaned_data.get("ativo", True))

                ClienteUser.objects.create(cliente=cliente, user=user, role=role, ativo=ativo)
                messages.success(request, "Usuário vinculado ao cliente.")
                return redirect("clientes:usuarios", pk=cliente.pk)

            messages.error(request, "Verifique os campos para vincular o usuário.")
            # cai para render abaixo com o add_form invalidado

        elif action == "update_role":
            role_form = ClienteUserRoleForm(request.POST)
            if role_form.is_valid():
                membership_id = role_form.cleaned_data["membership_id"]
                role = role_form.cleaned_data["role"]

                m = get_object_or_404(ClienteUser, pk=membership_id, cliente=cliente)
                m.role = role
                m.save(update_fields=["role"])
                messages.success(request, "Papel do usuário atualizado.")
                return redirect("clientes:usuarios", pk=cliente.pk)

            messages.error(request, "Não foi possível atualizar o papel. Verifique o formulário.")

        elif action == "toggle_active":
            toggle_form = ClienteUserToggleActiveForm(request.POST)
            if toggle_form.is_valid():
                membership_id = toggle_form.cleaned_data["membership_id"]
                m = get_object_or_404(ClienteUser, pk=membership_id, cliente=cliente)
                m.ativo = not m.ativo
                m.save(update_fields=["ativo"])
                messages.success(request, "Status do vínculo atualizado.")
                return redirect("clientes:usuarios", pk=cliente.pk)

            messages.error(request, "Não foi possível alterar o status do vínculo.")

        elif action == "remove":
            membership_id = (request.POST.get("membership_id") or "").strip()
            m = get_object_or_404(ClienteUser, pk=membership_id, cliente=cliente)
            # Remoção “soft” (você tem campo ativo justamente para isso)
            m.ativo = False
            m.save(update_fields=["ativo"])
            messages.success(request, "Usuário removido do cliente (vínculo desativado).")
            return redirect("clientes:usuarios", pk=cliente.pk)

        else:
            messages.error(request, "Ação inválida.")
            return redirect("clientes:usuarios", pk=cliente.pk)

    memberships = (
        ClienteUser.objects.select_related("user")
        .filter(cliente=cliente)
        .order_by("-ativo", "user__username", "id")
    )

    add_form = ClienteUserAddForm(cliente=cliente)
    return render(
        request,
        "clientes/cliente_usuarios.html",
        {
            "cliente": cliente,
            "memberships": memberships,
            "add_form": add_form,
        },
    )

@staff_required
def site_user_criar(request, pk: int = None):
    """
    Cria usuário do site (AUTH_USER_MODEL) e (opcionalmente) já vincula a um cliente.
    Se pk vier na URL, vincula automaticamente ao cliente.
    """
    cliente = None
    if pk is not None:
        cliente = get_object_or_404(Cliente, pk=pk)

    if request.method == "POST":
        form = SiteUserCreateForm(request.POST)
        role = (request.POST.get("role") or ClienteUser.ROLE_EDITOR).strip()
        vincular = bool(request.POST.get("vincular_agora"))

        # resolve o bound-field do username no Python (evita problemas no template)
        username_field = form._meta.model.USERNAME_FIELD
        username_bf = form[username_field]
        username_label = username_bf.label or "Usuário"

        if form.is_valid():
            user = form.save()

            if cliente and vincular:
                ClienteUser.objects.get_or_create(
                    cliente=cliente,
                    user=user,
                    defaults={"role": role, "ativo": True},
                )

            messages.success(request, "Usuário criado com sucesso.")
            if cliente:
                return redirect("clientes:usuarios", pk=cliente.pk)
            return redirect("clientes:lista")

        messages.error(request, "Corrija os campos indicados e tente novamente.")
    else:
        form = SiteUserCreateForm()
        username_field = form._meta.model.USERNAME_FIELD
        username_bf = form[username_field]
        username_label = username_bf.label or "Usuário"

    return render(
        request,
        "clientes/usuario_form.html",
        {
            "form": form,
            "cliente": cliente,
            "roles": ClienteUser.ROLE_CHOICES,
            "default_role": (request.POST.get("role") or ClienteUser.ROLE_EDITOR)
            if request.method == "POST"
            else ClienteUser.ROLE_EDITOR,
            "default_vincular": bool(request.POST.get("vincular_agora"))
            if request.method == "POST"
            else True,
            # NOVO: já envia o campo pronto para o template
            "username_bf": username_bf,
            "username_label": username_label,
        },
    )
