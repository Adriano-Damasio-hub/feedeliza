from django.urls import path
from . import views

app_name = "carrossel"

urlpatterns = [
    # --------------------------
    # CARROSSEL (runtime)
    # --------------------------
    path("", views.carrossel_home, name="home"),
    path("gerar-texto/", views.carrossel_input, name="input"),
    path("preview/", views.carrossel_preview, name="preview"),
    path("preview/<int:carrossel_id>/", views.carrossel_preview, name="preview_id"),
    path("carrossel/<int:carrossel_id>/approval/", views.carrossel_set_approval, name="approval"),
    path("gerar/", views.carrossel_generate_images, name="gerar_imagens"),
    path("gerar/<int:indice>/", views.carrossel_generate_single_image, name="gerar_imagem"),
    path("lista/", views.carrossel_lista, name="lista"),
    path("lista/excluir/", views.carrossel_bulk_delete, name="bulk_delete"),
    path("lista/aprovacao/", views.carrossel_bulk_approval, name="bulk_approval"),

    # --------------------------
    # CRUD TIPOS (staff)
    # --------------------------
    path("tipos/", views.tipo_lista, name="tipo_lista"),
    path("tipos/novo/", views.tipo_criar, name="tipo_criar"),
    path("tipos/<int:pk>/editar/", views.tipo_editar, name="tipo_editar"),
    path("tipos/<int:pk>/toggle/", views.tipo_toggle_ativo, name="tipo_toggle_ativo"),
    path("tipos/<int:pk>/excluir/", views.tipo_confirm_delete, name="tipo_confirm_delete"),
    path("tipos/<int:pk>/excluir/confirmar/", views.tipo_delete, name="tipo_delete"),
    path("tipos/<int:pk>/duplicar/", views.tipo_duplicar, name="tipo_duplicar"),

    # --------------------------
    # V2 - CRUD PlacidTemplate (staff)
    # --------------------------
    path("placid/templates/", views.placid_template_lista, name="placid_template_lista"),
    path("placid/templates/novo/", views.placid_template_criar, name="placid_template_criar"),
    path("placid/templates/<int:pk>/editar/", views.placid_template_editar, name="placid_template_editar"),
    path("placid/templates/<int:pk>/toggle/", views.placid_template_toggle_ativo, name="placid_template_toggle_ativo"),
    path("placid/templates/<int:pk>/excluir/", views.placid_template_confirm_delete, name="placid_template_confirm_delete"),
    path("placid/templates/<int:pk>/excluir/confirmar/", views.placid_template_delete, name="placid_template_delete"),

    # --------------------------
    # V2 - Vincular templates ao tipo (staff)
    # --------------------------
    path(
        "tipos/<int:pk>/templates-v2/",
        views.tipo_templates_v2,
        name="tipo_templates_v2",
    ),

    # --------------------------
    # V2 - Vincular slots ao template (staff)
    # --------------------------
    path(
        "placid/templates/<int:pk>/slots-v2/",
        views.placid_template_slots_v2,
        name="placid_template_slots_v2",
    ),

    # --------------------------
    # V2 - CRUD PlacidSlot (staff)
    # --------------------------
    path("placid/slots/", views.placid_slot_lista, name="placid_slot_lista"),
    path("placid/slots/novo/", views.placid_slot_criar, name="placid_slot_criar"),
    path("placid/slots/<int:pk>/editar/", views.placid_slot_editar, name="placid_slot_editar"),
    path("placid/slots/<int:pk>/toggle/", views.placid_slot_toggle_ativo, name="placid_slot_toggle_ativo"),
    path("placid/slots/<int:pk>/excluir/", views.placid_slot_confirm_delete, name="placid_slot_confirm_delete"),
    path("placid/slots/<int:pk>/excluir/confirmar/", views.placid_slot_delete, name="placid_slot_delete"),

    # --------------------------
    # V2 - CRUD PlacidImageAsset (staff)
    # --------------------------

    # LISTA GLOBAL (ESSA É A QUE OS TEMPLATES USAM)
    path(
        "placid/assets/",
        views.placid_asset_lista,
        name="placid_asset_lista",
    ),

    # CRIAR GLOBAL
    path(
        "placid/assets/novo/",
        views.placid_asset_criar,
        name="placid_asset_criar",
    ),

    # (OPCIONAL) LISTA / CRIAÇÃO POR SLOT
    path(
        "placid/slots/<int:slot_id>/assets/",
        views.placid_asset_lista,
        name="placid_asset_lista_slot",
    ),
    path(
        "placid/slots/<int:slot_id>/assets/novo/",
        views.placid_asset_criar,
        name="placid_asset_criar_slot",
    ),

    # AÇÕES NO ASSET
    path(
        "placid/assets/<int:pk>/editar/",
        views.placid_asset_editar,
        name="placid_asset_editar",
    ),
    path(
        "placid/assets/<int:pk>/toggle/",
        views.placid_asset_toggle_ativo,
        name="placid_asset_toggle_ativo",
    ),
    path(
        "placid/assets/<int:pk>/excluir/",
        views.placid_asset_confirm_delete,
        name="placid_asset_confirm_delete",
    ),
    path(
        "placid/assets/<int:pk>/excluir/confirmar/",
        views.placid_asset_delete,
        name="placid_asset_delete",
    ),

    path("save/<int:indice>/", views.carrossel_save_page, name="save_page"),
    path("novo/", views.carrossel_novo_vazio, name="novo_vazio"),
    path("carrossel/<int:carrossel_id>/page/add/", views.carrossel_add_page, name="add_page"),
    path("carrossel/<int:carrossel_id>/page/<int:page_id>/delete/", views.carrossel_delete_page, name="delete_page"),
    path("reorder-pages/<int:carrossel_id>/", views.carrossel_reorder_pages, name="reorder_pages"),
    path("logs/<int:carrossel_id>/", views.carrossel_logs, name="logs"),



]
