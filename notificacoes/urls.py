from django.urls import path
from . import views

app_name = "notificacoes"

urlpatterns = [
    path("notificacoes/", views.notification_list, name="list"),
    path("notificacoes/<int:pk>/", views.notification_open, name="open"),
    path("notificacoes/marcar-todas/", views.notification_mark_all_read, name="mark_all_read"),
    path("notificacoes/<int:pk>/marcar/", views.notification_mark_read, name="mark_read"),
]
