from importlib.metadata import version
from pathlib import Path

from decouple import Csv, config
from django.urls import reverse_lazy

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = config("SECRET_KEY", default="dev-secret-key-change-in-production")
SALT_KEY = config("SALT_KEY", default="dev-salt-key-change-in-production")
DEBUG = config("DEBUG", default=True, cast=bool)
ADMIN_URL = config("ADMIN_URL", default="admin/")

# Domain configuration - single source of truth for production
# Set DOMAIN=crm.example.com and everything else is derived
DOMAIN = config("DOMAIN", default="")

if DOMAIN:
    # Production: derive from DOMAIN
    ALLOWED_HOSTS = [DOMAIN]
    CSRF_TRUSTED_ORIGINS = [f"https://{DOMAIN}"]
else:
    # Development: use explicit config or defaults
    ALLOWED_HOSTS = config("ALLOWED_HOSTS", cast=Csv(), default="localhost,127.0.0.1")
    CSRF_TRUSTED_ORIGINS = config("CSRF_TRUSTED_ORIGINS", cast=Csv(), default="")

# Security settings for production (behind reverse proxy)
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    CSRF_COOKIE_SECURE = True
    SESSION_COOKIE_SECURE = True
    # Browsers that have visited once refuse plain http for this host for a year
    SECURE_HSTS_SECONDS = 31_536_000

# Refuse API and MCP calls that did not arrive over https, before any token or key is looked at
API_REQUIRE_HTTPS = not DEBUG

SITE_ID = 1
SITE_NAME = config("SITE_NAME", default="Micro CRM")

VERSION = version("crm")

# Gemini API
GEMINI_API_KEY = config("GEMINI_API_KEY", default="")

INSTALLED_APPS = [
    "unfold",
    "unfold.contrib.filters",
    "unfold.contrib.forms",
    "unfold.contrib.inlines",
    "unfold.contrib.simple_history",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sites",
    # third party
    "ninja_extra",
    "solo",
    "simple_history",
    "django_google_sso",
    "django_celery_results",
    "django_celery_beat",
    # apps
    "leads",
]

MIDDLEWARE = [
    "crm.middleware.RequireHttpsForTokensMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "simple_history.middleware.HistoryRequestMiddleware",
    "crm.middleware.NonAtomicSendMiddleware",
]

ROOT_URLCONF = "crm.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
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

WSGI_APPLICATION = "crm.wsgi.application"

if DEBUG:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": config("DB_NAME", default="crm"),
            "USER": config("DB_USER", default="crm"),
            "PASSWORD": config("DB_PASSWORD", default="crm"),
            "HOST": config("DB_HOST", default="localhost"),
            "PORT": config("DB_PORT", default="5432"),
            "ATOMIC_REQUESTS": True,
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Europe/Rome"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "static"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# API
API_KEY = config("API_KEY", default="dev-api-key")
# Max emails one user may send per day through the token-authenticated draft send API
EMAIL_SEND_DAILY_LIMIT_PER_USER = config("EMAIL_SEND_DAILY_LIMIT_PER_USER", cast=int, default=50)

# Redis & Celery
REDIS_HOST = config("REDIS_HOST", default="localhost")
REDIS_PORT = config("REDIS_PORT", cast=int, default=6379)
REDIS_DB = config("REDIS_DB", cast=int, default=0)

CELERY_BROKER_URL = f"redis://{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}"
CELERY_ACCEPT_CONTENT = ["application/json"]
CELERY_RESULT_EXTENDED = True
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_RESULT_BACKEND = "django-db"
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_ALWAYS_EAGER = config("CELERY_TASK_ALWAYS_EAGER", cast=bool, default=DEBUG)
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True

# Google SSO
GOOGLE_SSO_ALLOWABLE_DOMAINS = ["*"]
GOOGLE_SSO_CLIENT_ID = config("GOOGLE_SSO_CLIENT_ID", default="fake-id")
GOOGLE_SSO_CLIENT_SECRET = config("GOOGLE_SSO_CLIENT_SECRET", default="fake-secret")
GOOGLE_SSO_PROJECT_ID = config("GOOGLE_SSO_PROJECT_ID", default="fake-project-id")
GOOGLE_SSO_AUTO_CREATE_USERS = True
GOOGLE_SSO_ALWAYS_UPDATE_USER_DATA = True
GOOGLE_SSO_SUPERUSER_LIST = [
    email for email in config("GOOGLE_SSO_SUPERUSER_LIST", cast=Csv(), default="") if "@" in email
]
GOOGLE_SSO_STAFF_LIST = GOOGLE_SSO_SUPERUSER_LIST
SSO_SHOW_FORM_ON_ADMIN_PAGE = True

# Gmail OAuth2 (per-user email sending via Gmail API)
GMAIL_SCOPES: list[str] = [
    "https://www.googleapis.com/auth/gmail.send",
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
]
GMAIL_ALLOWED_DOMAIN: str = config("GMAIL_ALLOWED_DOMAIN", default="")

# Email
EMAIL_HOST = config("EMAIL_HOST", default="smtp.gmail.com")
EMAIL_PORT = config("EMAIL_PORT", default=587, cast=int)
EMAIL_HOST_USER = config("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = config("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = config("EMAIL_USE_TLS", default=True, cast=bool)
EMAIL_USE_SSL = config("EMAIL_USE_SSL", default=False, cast=bool)
DEFAULT_FROM_EMAIL = config("DEFAULT_FROM_EMAIL", default="MicroCRM <noreply@example.com>")
EMAIL_DRY_RUN = config("EMAIL_DRY_RUN", default=DEBUG, cast=bool)
RESEND_API_KEY = config("RESEND_API_KEY", default="")

if EMAIL_DRY_RUN:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
else:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"

# Unfold
UNFOLD = {
    "SITE_TITLE": SITE_NAME,
    "SITE_HEADER": SITE_NAME,
    "SITE_URL": "/",
    "DASHBOARD_CALLBACK": "crm.dashboard.dashboard_callback",
    "SHOW_HISTORY": True,
    "SHOW_VIEW_ON_SITE": False,
    "THEME": "dark",
    "STYLES": [
        lambda request: "https://fonts.googleapis.com/css2?family=Poppins:wght@300;400;500;600&display=swap",
        lambda request: "/static/nova.css",
    ],
    "SCRIPTS": [lambda request: "/static/nova.js"],
    "COLORS": {
        "base": {
            "50": "245 250 247",
            "100": "232 242 237",
            "200": "209 226 219",
            "300": "170 195 185",
            "400": "126 154 143",
            "500": "86 115 104",
            "600": "56 86 75",
            "700": "31 61 50",
            "800": "16 42 33",
            "900": "8 28 21",
            "950": "4 16 12",
        },
        "primary": {
            "50": "236 250 244",
            "100": "209 244 229",
            "200": "167 230 205",
            "300": "145 221 181",
            "400": "79 196 150",
            "500": "41 168 122",
            "600": "31 140 101",
            "700": "25 113 82",
            "800": "20 92 67",
            "900": "13 66 49",
            "950": "6 31 24",
        },
    },
    "SIDEBAR": {
        "show_search": True,
        "show_all_applications": False,
        "navigation": [
            {
                "title": "Dashboard",
                "separator": False,
                "items": [
                    {"title": "Dashboard", "icon": "home", "link": reverse_lazy("admin:index")},
                ],
            },
            {
                "title": "Leads",
                "separator": True,
                "collapsible": True,
                "items": [
                    {"title": "Leads", "icon": "person_add", "link": reverse_lazy("admin:leads_lead_changelist")},
                    {"title": "Pipeline", "icon": "view_kanban", "link": reverse_lazy("admin:leads_lead_pipeline")},
                    {"title": "Actions", "icon": "task_alt", "link": reverse_lazy("admin:leads_action_changelist")},
                    {
                        "title": "Outreach Messages",
                        "icon": "forum",
                        "link": reverse_lazy("admin:leads_outreachmessage_changelist"),
                    },
                    {
                        "title": "Lead Types",
                        "icon": "category",
                        "link": reverse_lazy("admin:leads_leadtype_changelist"),
                    },
                    {"title": "Tags", "icon": "label", "link": reverse_lazy("admin:leads_tag_changelist")},
                    {"title": "Cities", "icon": "location_city", "link": reverse_lazy("admin:leads_city_changelist")},
                ],
            },
            {
                "title": "Email",
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": "Draft new email",
                        "icon": "edit_square",
                        "link": reverse_lazy("admin:leads_lead_compose"),
                    },
                    {
                        "title": "Templates",
                        "icon": "draft",
                        "link": reverse_lazy("admin:leads_emailtemplate_changelist"),
                    },
                    {
                        "title": "Drafts",
                        "icon": "edit_note",
                        "link": reverse_lazy("admin:leads_emaildraft_changelist"),
                    },
                    {
                        "title": "Sent Emails",
                        "icon": "outgoing_mail",
                        "link": reverse_lazy("admin:leads_emailsent_changelist"),
                    },
                    {
                        "title": "Gmail Connections",
                        "icon": "mail",
                        "link": reverse_lazy("admin:leads_gmailconnection_changelist"),
                    },
                    {
                        "title": "Signatures",
                        "icon": "signature",
                        "link": reverse_lazy("admin:leads_emailsignature_changelist"),
                    },
                    {
                        "title": "API Tokens",
                        "icon": "key",
                        "link": reverse_lazy("admin:leads_userapitoken_changelist"),
                    },
                    {
                        "title": "Sending Addresses",
                        "icon": "outgoing_mail",
                        "link": reverse_lazy("admin:leads_resendsender_changelist"),
                    },
                ],
            },
            {
                "title": "Auth",
                "separator": True,
                "collapsible": True,
                "items": [
                    {"title": "Users", "icon": "person", "link": reverse_lazy("admin:auth_user_changelist")},
                    {"title": "Groups", "icon": "group", "link": reverse_lazy("admin:auth_group_changelist")},
                ],
            },
        ],
    },
}
