from django.urls import path
from . import views

app_name = "wordpress"

urlpatterns = [
    # ===== NOVO FLUXO (CANÔNICO) =====
    path("wordpress/posts/", views.wp_post_list_all, name="post_list"),
    path("wordpress/posts/novo/", views.wp_post_create_any, name="post_create"),
    path("wordpress/posts/<int:post_id>/editar/", views.wp_post_edit_any, name="post_edit"),
    path("wordpress/posts/<int:post_id>/logs/", views.wp_post_logs, name="post_logs"),
    path("wordpress/posts/<int:post_id>/approval/", views.wp_post_set_approval, name="post_set_approval"),
    path("wordpress/posts/<int:post_id>/excluir/", views.wp_post_confirm_delete_any, name="post_confirm_delete"),
    path("wordpress/posts/<int:post_id>/excluir/confirmar/", views.wp_post_delete_any, name="post_delete"),
    path("wordpress/posts/<int:post_id>/publicar/", views.wp_post_publish_any, name="post_publish"),
    path("wordpress/posts/bulk-delete/", views.wp_post_bulk_delete, name="post_bulk_delete"),
    path("wordpress/posts/bulk-approval/", views.wp_post_bulk_approval, name="post_bulk_approval"),

    # Sync continua sendo por cliente (faz sentido: sincroniza daquele WP)
    path("wordpress/clientes/<int:cliente_id>/sync/", views.wp_sync_now, name="sync_now"),
    path("wordpress/clientes/<int:cliente_id>/categorias/sincronizar/", views.wp_sync_categories, name="sync_categories"),

    # Carrossel (já existia global; mantemos)
    path("wordpress/posts/<int:post_id>/carrossel/gerar/", views.wp_post_generate_carousel, name="post_generate_carousel"),

    # ===== LEGADO (REDIRECT) =====
    path("clientes/<int:cliente_id>/wordpress/posts/", views.wp_post_list_legacy, name="post_list_legacy"),
    path("clientes/<int:cliente_id>/wordpress/posts/novo/", views.wp_post_create_legacy, name="post_create_legacy"),
    path("clientes/<int:cliente_id>/wordpress/posts/<int:post_id>/editar/", views.wp_post_edit_legacy, name="post_edit_legacy"),
    path("clientes/<int:cliente_id>/wordpress/posts/<int:post_id>/excluir/", views.wp_post_confirm_delete_legacy, name="post_confirm_delete_legacy"),
    path("clientes/<int:cliente_id>/wordpress/posts/<int:post_id>/excluir/confirmar/", views.wp_post_delete_legacy, name="post_delete_legacy"),
    path("clientes/<int:cliente_id>/wordpress/posts/<int:post_id>/publicar/", views.wp_post_publish_legacy, name="post_publish_legacy"),
    path("clientes/<int:cliente_id>/wordpress/sync/", views.wp_sync_now, name="sync_now_legacy"),
    path("clientes/<int:cliente_id>/wordpress/categorias/sincronizar/", views.wp_sync_categories, name="sync_categories_legacy"),
]
