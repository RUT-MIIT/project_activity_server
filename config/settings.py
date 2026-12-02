from datetime import timedelta
import os
from pathlib import Path

from corsheaders.defaults import default_headers, default_methods
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# Load environment variables from .env
load_dotenv()


# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.getenv("SECRET_KEY")
if not SECRET_KEY or not SECRET_KEY.strip():
    raise ImproperlyConfigured("SECRET_KEY must be set in the environment")

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.getenv("DEBUG", "false").lower() in ("true", "1", "yes")

ALLOWED_HOSTS = ["*"]

# Reverse proxy and CSRF configuration (comma-separated values in .env).
secure_proxy_ssl_header = os.getenv("SECURE_PROXY_SSL_HEADER", "").strip()
if secure_proxy_ssl_header:
    proxy_header_parts = tuple(
        part.strip() for part in secure_proxy_ssl_header.split(",", maxsplit=1)
    )
    if len(proxy_header_parts) != 2 or not all(proxy_header_parts):
        raise ImproperlyConfigured(
            "SECURE_PROXY_SSL_HEADER must contain HEADER_NAME,HEADER_VALUE"
        )
    SECURE_PROXY_SSL_HEADER = proxy_header_parts
else:
    SECURE_PROXY_SSL_HEADER = None

CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]


# Application definition

INSTALLED_APPS = [
    "corsheaders",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "django_filters",
    "rest_framework_simplejwt",
    "drf_spectacular",
    "accounts",
    "ai",
    "showcase",
    "teams",
    "workflow.apps.WorkflowConfig",
    "allauth",
    "allauth.account",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

BOARD_ALLOWED_ORIGINS = [
    value.strip()
    for value in os.getenv("BOARD_ALLOWED_ORIGINS", "").split(",")
    if value.strip()
]
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            "hosts": [
                {
                    "address": os.getenv("BOARD_REDIS_URL", "redis://127.0.0.1:6379/0"),
                    # Channels waits up to 5 seconds for a message on an idle queue.
                    "socket_timeout": 15,
                }
            ],
        },
    }
}


# Workers AI uses different tokens for inference and account analytics.
CLOUDFLARE_ACCOUNT_ID = os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip()
CLOUDFLARE_API_TOKEN = os.getenv("CLOUDFLARE_API_TOKEN", "").strip()
CLOUDFLARE_ANALYTICS_TOKEN = os.getenv("CLOUDFLARE_ANALYTICS_TOKEN", "").strip()


# Database
# https://docs.djangoproject.com/en/5.2/ref/settings/#databases

DATABASES = {
    "default": {
        "ENGINE": os.environ.get("DB_ENGINE", "django.db.backends.sqlite3"),
        "NAME": os.environ.get("DB_NAME", BASE_DIR / "db.sqlite3"),
        "USER": os.environ.get("DB_USER", ""),
        "PASSWORD": os.environ.get("DB_PASSWORD", ""),
        "HOST": os.environ.get("DB_HOST", ""),
        "PORT": os.environ.get("DB_PORT", ""),
    }
}


# Password validation
# https://docs.djangoproject.com/en/5.2/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "UserAttributeSimilarityValidator"
        ),
    },
    {
        "NAME": ("django.contrib.auth.password_validation." "MinimumLengthValidator"),
    },
    {
        "NAME": ("django.contrib.auth.password_validation." "CommonPasswordValidator"),
    },
    {
        "NAME": ("django.contrib.auth.password_validation." "NumericPasswordValidator"),
    },
]


# Internationalization
# https://docs.djangoproject.com/en/5.2/topics/i18n/

LANGUAGE_CODE = "ru"

TIME_ZONE = "UTC"

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.2/howto/static-files/

STATIC_URL = "/backend-static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# Media files (user uploads)
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# Default primary key field type
# https://docs.djangoproject.com/en/5.2/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# DRF и JWT настройки
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    "DEFAULT_FILTER_BACKENDS": ("django_filters.rest_framework.DjangoFilterBackend",),
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_RATES": {
        "ai_generate": os.getenv("AI_GENERATION_RATE", "10/min"),
        "preregistered_student": "60/hour",
    },
}

# OpenAPI 3 (drf-spectacular) — схема для Swagger UI и импорта в Postman
SPECTACULAR_SETTINGS = {
    "TITLE": "Project Activity API",
    "DESCRIPTION": (
        "API проектной деятельности студентов.\n\n"
        "## Авторизация\n"
        "JWT Bearer: получите `access` через `POST /api/accounts/login/`, "
        "затем Authorize → `Bearer <access>`.\n\n"
        "## Postman\n"
        "Импортируйте схему: Import → Link → "
        "`http://localhost:8000/api/schema/` (local) "
        "или `https://pd.emiit.ru/api/schema/` (prod). "
        "Включите синхронизацию с источником (Keep in sync / Update from definition)."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "SCHEMA_PATH_PREFIX": r"/api/",
    "SECURITY": [{"bearerAuth": []}],
    "APPEND_COMPONENTS": {
        "securitySchemes": {
            "bearerAuth": {
                "type": "http",
                "scheme": "bearer",
                "bearerFormat": "JWT",
                "description": "JWT access token из /api/accounts/login/",
            }
        }
    },
    "TAGS": [
        {"name": "accounts", "description": "Auth, пользователи, роли, семестры"},
        {"name": "teams", "description": "Команды, направления, учебные группы"},
        {"name": "showcase", "description": "Заявки, треки, справочники витрины"},
    ],
    "PREPROCESSING_HOOKS": [
        "config.schema.exclude_auth_api_duplicate",
    ],
}

# Кастомная модель пользователя
AUTH_USER_MODEL = "accounts.User"

# Настройки SimpleJWT: бесконечное время действия токенов
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(days=36500),  # ~100 лет
    "REFRESH_TOKEN_LIFETIME": timedelta(days=36500),
}

CORS_ALLOW_ALL_ORIGINS = True

# Разрешаем нестандартный заголовок, который присылает фронтенд (например, 'body')
CORS_ALLOW_HEADERS = list(default_headers) + [
    "body",
]

# Явно укажем методы, обрабатываемые CORS preflight (по умолчанию и так разрешены)
CORS_ALLOW_METHODS = list(default_methods)


# Email settings
# По умолчанию сохраняем письма в файлы (удобно для локальной отладки)
EMAIL_BACKEND = os.getenv(
    "EMAIL_BACKEND",
    "django.core.mail.backends.filebased.EmailBackend",
)
EMAIL_FILE_PATH = BASE_DIR / "sent_emails"

# Если выбран SMTP-бэкенд, корректно приводим типы и параметры
if EMAIL_BACKEND.endswith("smtp.EmailBackend"):
    EMAIL_HOST = os.getenv("EMAIL_HOST", "")
    EMAIL_PORT = int(os.getenv("EMAIL_PORT", "465"))
    EMAIL_USE_SSL = os.getenv("EMAIL_USE_SSL", "true").lower() == "true"
    EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "false").lower() == "true"
    # Нельзя одновременно SSL и TLS
    if EMAIL_USE_SSL and EMAIL_USE_TLS:
        EMAIL_USE_TLS = False
    EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
    EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
    EMAIL_TIMEOUT = int(os.getenv("EMAIL_TIMEOUT", "20"))

SERVER_EMAIL = os.getenv("EMAIL_HOST_USER", "no-reply@example.com")
DEFAULT_FROM_EMAIL = os.getenv("EMAIL_HOST_USER", "no-reply@example.com")
FRONT_END = os.environ.get("FRONT_END", "http://localhost:3000")
# Запасной адрес, если в Settings нет непустого admin_email.
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "")
# Путь к карточке заявки на фронте; {id} — подставляется id заявки
FRONT_END_APPLICATION_PATH = os.environ.get(
    "FRONT_END_APPLICATION_PATH", "/my-applications/app/{id}"
)


SWAGGER_USE_COMPAT_RENDERERS = False
