from rest_framework import serializers

def serializer_for(model):
    # Cria a classe dinamicamente para injetar o model no escopo de Meta sem NameError
    Meta = type("Meta", (), {"model": model, "fields": "__all__"})
    return type(
        f"{model.__name__}Serializer",
        (serializers.ModelSerializer,),
        {"Meta": Meta},
    )