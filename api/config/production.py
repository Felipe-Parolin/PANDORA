import os
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured

from .settings import *

DEBUG = False
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 16:
    raise ImproperlyConfigured("Configure uma chave aleatória de pelo menos 50 caracteres em DJANGO_SECRET_KEY.")

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS")
if not ALLOWED_HOSTS or any(host.startswith(("*", ".")) for host in ALLOWED_HOSTS):
    raise ImproperlyConfigured("Informe nomes de host específicos em DJANGO_ALLOWED_HOSTS.")

if DATABASES["default"]["ENGINE"] != "django.db.backends.postgresql" or not DATABASES["default"]["PASSWORD"]:
    raise ImproperlyConfigured("Em produção, configure PostgreSQL e informe DB_PASSWORD.")

for setting in ("FRONTEND_URL", "BACKEND_PUBLIC_URL"):
    public_url = urlsplit(os.environ.get(setting, ""))
    if public_url.scheme != "https" or not public_url.hostname:
        raise ImproperlyConfigured(f"{setting} deve apontar para a URL pública HTTPS.")

CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")
FREIGHT_ROUTING_URL = os.environ.get("FREIGHT_ROUTING_URL", "").strip()
GEOCODING_ENABLED = os.environ.get("GEOCODING_ENABLED", "false").lower() == "true"
if GEOCODING_ENABLED:
    geocoding_server = urlsplit(GEOCODING_SEARCH_URL)
    if not geocoding_server.hostname or geocoding_server.scheme not in {"http", "https"}:
        raise ImproperlyConfigured("Configure GEOCODING_SEARCH_URL para habilitar a geocodificação.")
AI_ENABLED = os.environ.get("AI_ENABLED", "false").lower() == "true"
REST_FRAMEWORK["DEFAULT_RENDERER_CLASSES"] = ("rest_framework.renderers.JSONRenderer",)

SECURE_SSL_REDIRECT = True
if os.environ.get("DJANGO_TRUST_PROXY") == "true":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_HSTS_SECONDS = 31536000
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
CSRF_COOKIE_HTTPONLY = True
SESSION_COOKIE_AGE = 8 * 60 * 60

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "pandora_cache",
    },
}
REST_FRAMEWORK["NUM_PROXIES"] = 1 if os.environ.get("DJANGO_TRUST_PROXY") == "true" else 0
SIMPLE_JWT["ACCESS_TOKEN_LIFETIME"] = timedelta(minutes=30)

# HTTPS e HSTS são aplicados apenas ao host que está sob controle deste deploy.
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]
