# core/middleware.py
from __future__ import annotations

from django.conf import settings
from django.contrib.auth.views import redirect_to_login


class LoginRequiredMiddleware:
    """
    Exige login para páginas HTML, mas NÃO interfere na API (/api/),
    nem em estáticos/mídia/login.
    """

    def __init__(self, get_response):
        self.get_response = get_response

        self.login_url = (getattr(settings, "LOGIN_URL", "/login/") or "/login/").rstrip("/") + "/"
        self.static_url = (getattr(settings, "STATIC_URL", "/static/") or "/static/").rstrip("/") + "/"
        self.media_url = (getattr(settings, "MEDIA_URL", "/media/") or "/media/").rstrip("/") + "/"

        # Rotas públicas (prefixos)
        self.public_prefixes = (
            self.login_url,
            "/logout/",
            self.static_url,
            self.media_url,
            "/admin/",
            "/docs/",
            "/schema/",
        )

        # API: bypass total (DRF/JWT devem responder 401/403 JSON, não HTML)
        self.api_prefix = "/api/"

    def __call__(self, request):
        path = request.path_info or "/"

        # Não quebrar CORS preflight
        if request.method == "OPTIONS":
            return self.get_response(request)

        # NÃO redirecionar API
        if path.startswith(self.api_prefix):
            return self.get_response(request)

        # Liberar rotas públicas
        for prefix in self.public_prefixes:
            if path.startswith(prefix):
                return self.get_response(request)

        # Autenticado? segue.
        user = getattr(request, "user", None)
        if user and user.is_authenticated:
            return self.get_response(request)

        # Redireciona para login com ?next=...
        return redirect_to_login(request.get_full_path(), login_url=self.login_url)
