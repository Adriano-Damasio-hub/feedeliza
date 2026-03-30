from django.apps import apps
from rest_framework.routers import DefaultRouter
from django.conf import settings
from .viewsets import make_viewset

router = DefaultRouter()

allowed = set(getattr(settings, "API_ALLOWED_APPS", []))
for model in apps.get_models():
    app_label = model._meta.app_label
    if allowed and app_label not in allowed:
        continue
    if model._meta.auto_created:
        continue  # ignora through models automáticas
    basename = f"{app_label}-{model._meta.model_name}"
    prefix = f"{app_label}/{model._meta.model_name}"  # ex.: processos/cadbanco
    router.register(prefix, make_viewset(model), basename=basename)
