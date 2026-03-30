from django.contrib import admin
from django.urls import path, include
from django.contrib.auth import views as auth_views
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    # Área administrativa
    path('admin/', admin.site.urls),

    # Autenticação
    path('login/', auth_views.LoginView.as_view(), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),

    # 🔴 CARROSSEL COMO PÁGINA RAIZ
    path('', include('carrossel.urls')),


    # API / Docs
    path('api/', include('api.urls'), name='schema'),
    path('schema/', SpectacularAPIView.as_view(), name='schema'),
    path('docs/', SpectacularSwaggerView.as_view(url_name='schema'), name='swagger-ui'),
    path("", include("publer.urls")),
    path("", include("planejamento.urls")),
    path("clientes/", include("clientes.urls")),
    path("", include("wordpress.urls")),
    path("", include("notificacoes.urls")),
]

urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
