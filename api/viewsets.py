# api/viewsets.py
from __future__ import annotations

from django.db import models as dj_models
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import permissions, viewsets
from rest_framework.filters import OrderingFilter, SearchFilter

from .serializers import serializer_for


_UNSUPPORTED_FILTER_FIELD_TYPES = (dj_models.FileField, dj_models.ImageField)


def _local_concrete_fields(model):
    """
    Retorna apenas campos concretos do model (não reversos), para evitar bagunça.
    """
    # model._meta.fields já é só campo concreto local (inclui FK/OneToOne como field local)
    return list(model._meta.fields)


def _filterable_fields(model) -> list[str]:
    """
    Campos que vamos permitir no filterset_fields.
    Importante: EXCLUÍMOS ImageField/FileField porque o django-filter
    não consegue gerar filtro automático para esses tipos (seu erro original).
    """
    fields: list[str] = []
    for f in _local_concrete_fields(model):
        if isinstance(f, _UNSUPPORTED_FILTER_FIELD_TYPES):
            continue
        fields.append(f.name)
    return fields


def _ordering_fields(model) -> list[str]:
    """
    Ordering é mais permissivo; pode incluir praticamente qualquer campo concreto.
    """
    fields = [f.name for f in _local_concrete_fields(model)]
    if "pk" not in fields:
        fields.append("pk")
    return fields


def _search_fields(model) -> list[str]:
    """
    Search apenas para CharField/TextField.
    """
    fields: list[str] = []
    for f in _local_concrete_fields(model):
        if isinstance(f, (dj_models.CharField, dj_models.TextField)):
            fields.append(f.name)
    return fields


def make_viewset(model):
    """
    Gera um ModelViewSet para o model informado.
    Nota: atributos como ordering_fields/filterset_fields NÃO podem ser setados
    dentro do corpo da classe usando variáveis locais da função (escopo de classe),
    então setamos depois.
    """
    filter_fields = _filterable_fields(model)
    ordering_fields = _ordering_fields(model)
    search_fields = _search_fields(model)

    SerializerCls = serializer_for(model)

    class GenericViewSet(viewsets.ModelViewSet):
        queryset = model.objects.all().order_by("pk")
        serializer_class = SerializerCls
        permission_classes = [permissions.IsAuthenticated]

        filter_backends = [DjangoFilterBackend, OrderingFilter, SearchFilter]

    # Setar fora do corpo da classe (evita NameError)
    GenericViewSet.filterset_fields = filter_fields
    GenericViewSet.ordering_fields = ordering_fields
    GenericViewSet.search_fields = search_fields

    GenericViewSet.__name__ = f"{model.__name__}ViewSet"
    return GenericViewSet
