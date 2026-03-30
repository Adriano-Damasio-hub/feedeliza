from django.urls import path
from . import views

app_name = "planejamento"

urlpatterns = [
    path("planejamento/", views.planejamento_calendar, name="calendar"),
    path("planejamento/salvar/", views.planejamento_set, name="set"),
    path("planejamento/mover/", views.planejamento_move, name="move"),
]
