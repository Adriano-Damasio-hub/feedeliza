from django.contrib import admin
from . import models as m

for name in dir(m):
    obj = getattr(m, name)
    try:
        from django.db import models as dj_models
        if isinstance(obj, type) and issubclass(obj, dj_models.Model) and obj is not dj_models.Model:
            admin.site.register(obj)
    except Exception:
        pass
