"""
Django settings for core project.

Adaptado para exigir login global via middleware personalizado.
"""

import os
import sys
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
RUNNING_TESTS = len(sys.argv) > 1 and sys.argv[1] == "test"


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: list[str]) -> list[str]:
    value = os.environ.get(name)
    if value is None:
        return list(default)
    items = []
    for chunk in value.replace("\n", ",").split(","):
        item = chunk.strip()
        if item:
            items.append(item)
    return items


DJANGO_ENV = (os.environ.get("DJANGO_ENV") or "development").strip().lower()
IS_PRODUCTION_ENV = DJANGO_ENV in {"prod", "production"}
IS_STAGING_ENV = DJANGO_ENV in {"staging", "hml", "homolog", "homologacao"}

# ======================================================
# SEGURANÇA
# ======================================================
DEBUG = env_bool("DJANGO_DEBUG", default=RUNNING_TESTS or not IS_PRODUCTION_ENV)

SECRET_KEY = (os.environ.get("DJANGO_SECRET_KEY") or "").strip()
if not SECRET_KEY:
    if DEBUG or RUNNING_TESTS:
        SECRET_KEY = "feedeliza-insecure-local-dev-key"
    else:
        raise RuntimeError("DJANGO_SECRET_KEY não configurado para runtime não-dev.")

default_allowed_hosts = ["feedeliza.com", "www.feedeliza.com", "127.0.0.1", "localhost"]
if IS_STAGING_ENV:
    default_allowed_hosts.append("hml.feedeliza.com")
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", default_allowed_hosts)

default_csrf_trusted_origins = [
    "https://feedeliza.com",
    "https://www.feedeliza.com",
    "http://feedeliza.com",
    "http://www.feedeliza.com",
    "http://127.0.0.1:8011",
    "http://localhost:8011",
]
if IS_STAGING_ENV:
    default_csrf_trusted_origins.extend(
        [
            "https://hml.feedeliza.com",
            "http://hml.feedeliza.com",
            "http://127.0.0.1:8111",
            "http://localhost:8111",
        ]
    )
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS", default_csrf_trusted_origins)

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", default=False)
SESSION_COOKIE_SECURE = env_bool("SESSION_COOKIE_SECURE", default=False)
CSRF_COOKIE_SECURE = env_bool("CSRF_COOKIE_SECURE", default=False)
SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "0") or "0")
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", default=False)
SECURE_HSTS_PRELOAD = env_bool("SECURE_HSTS_PRELOAD", default=False)

# ======================================================
# APLICAÇÕES
# ======================================================
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',
    "rest_framework",
    "django_filters",
    "drf_spectacular",
    "corsheaders",
    'carrossel',
    'api',
    'clientes',
    'wordpress',
    'publer',
    'planejamento',
    'notificacoes.apps.NotificacoesConfig',
]

# ======================================================
# MIDDLEWARE
# ======================================================
MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    'django.middleware.security.SecurityMiddleware',
    "whitenoise.middleware.WhiteNoiseMiddleware",
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    # >>> Nosso middleware para obrigar login <<<
    'core.middleware.LoginRequiredMiddleware',
]

CORS_ALLOW_ALL_ORIGINS = env_bool("CORS_ALLOW_ALL_ORIGINS", default=True)

REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": (
        "rest_framework.permissions.IsAuthenticated",
    ),
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
    "DEFAULT_FILTER_BACKENDS": (
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.OrderingFilter",
        "rest_framework.filters.SearchFilter",
    ),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Feedeliza API",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

# (Opcional) SIMPLE_JWT ajustes mínimos
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=60),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
}

# (SUGESTÃO) Delimitar apps liberados na auto-API:
API_ALLOWED_APPS = {"carrossel", "wordpress", "publer"}  # ajuste conforme necessário


ROOT_URLCONF = 'core.urls'

# ======================================================
# TEMPLATES
# ======================================================
TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        # Pasta de templates global
        'DIRS': [ BASE_DIR / 'templates' ],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'notificacoes.context_processors.notifications_context',
            ],
        },
    },
]

WSGI_APPLICATION = 'core.wsgi.application'

# ======================================================
# BANCO DE DADOS
# ======================================================
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.environ.get("POSTGRES_DB", "feedeliza"),
        'USER': os.environ.get("POSTGRES_USER", "feedeliza"),
        'PASSWORD': os.environ.get("POSTGRES_PASSWORD", ""),
        'HOST': os.environ.get("POSTGRES_HOST", "127.0.0.1"),
        'PORT': os.environ.get("POSTGRES_PORT", "5432"),
        'CONN_MAX_AGE': int(os.environ.get("POSTGRES_CONN_MAX_AGE", "0") or "0"),
        'OPTIONS': {
            'connect_timeout': int(os.environ.get("POSTGRES_CONNECT_TIMEOUT", "5") or "5"),
            'sslmode': os.environ.get("POSTGRES_SSLMODE", "disable"),
            'application_name': os.environ.get("POSTGRES_APPLICATION_NAME", "feedeliza_django"),
            'options': f"-c search_path={os.environ.get('POSTGRES_SEARCH_PATH', 'feedeliza')}",
        },
    }
}

USE_POSTGRES_FOR_TESTS = os.environ.get("FEEDELIZA_TEST_USE_POSTGRES", "").strip().lower() in {"1", "true", "yes"}

if RUNNING_TESTS and not USE_POSTGRES_FOR_TESTS:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:",
        }
    }

# ======================================================
# VALIDAÇÃO DE SENHAS
# ======================================================
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# ======================================================
# INTERNACIONALIZAÇÃO
# ======================================================
LANGUAGE_CODE = 'pt-br'
TIME_ZONE = 'America/Sao_Paulo'
USE_I18N = True
USE_TZ = True


USE_THOUSAND_SEPARATOR = True
THOUSAND_SEPARATOR = '.'
DECIMAL_SEPARATOR = ','

# ======================================================
# ARQUIVOS ESTÁTICOS
# ======================================================
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = Path(os.environ.get("DJANGO_STATIC_ROOT", str(BASE_DIR / "staticfiles")))
STATICFILES_STORAGE = "whitenoise.storage.CompressedManifestStaticFilesStorage"

# ======================================================
# PADRÕES DE LOGIN / LOGOUT
# ======================================================
LOGIN_URL = '/login/'
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/login/'

# ======================================================
# CHAVE PRIMÁRIA PADRÃO
# ======================================================
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# ======================================================
# NOTIFICAÇÕES
# ======================================================
NOTIFICATIONS_WEBHOOK_URL = (os.environ.get("NOTIFICATIONS_WEBHOOK_URL") or "").strip()
NOTIFICATIONS_SEND_EMAIL = env_bool("NOTIFICATIONS_SEND_EMAIL", default=False)

PLACID_API_KEY = (os.environ.get("PLACID_API_KEY") or "").strip()
PUBLER_API_TOKEN = (os.environ.get("PUBLER_API_TOKEN") or "").strip()
N8N_WEBHOOK_URL = (os.environ.get("N8N_WEBHOOK_URL") or "").strip()

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
