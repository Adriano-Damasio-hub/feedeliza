from django.urls import path
from . import views

app_name = "publer"

urlpatterns = [
    path("clientes/<int:cliente_id>/publer/", views.cliente_publer_config, name="cliente_config"),
    path("carrossel/<int:carousel_id>/send/", views.publer_send_carousel, name="send_carousel"),
    path("carrossel/<int:carousel_id>/job-status/", views.publer_carousel_job_status, name="carousel_job_status"),
]
