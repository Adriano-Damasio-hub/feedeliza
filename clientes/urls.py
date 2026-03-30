from django.urls import path
from . import views

app_name = "clientes"

urlpatterns = [
    path("", views.cliente_lista, name="lista"),
    path("novo/", views.cliente_criar, name="criar"),
    path("<int:pk>/", views.cliente_editar, name="editar"),
    path("<int:pk>/excluir/", views.cliente_confirm_delete, name="confirm_delete"),
    path("<int:pk>/excluir/confirmar/", views.cliente_delete, name="delete"),
    path("<int:pk>/usuarios/", views.cliente_usuarios, name="usuarios"),
    path("usuarios/novo/", views.site_user_criar, name="user_criar"),
    path("<int:pk>/usuarios/novo/", views.site_user_criar, name="user_criar_para_cliente"),

]
