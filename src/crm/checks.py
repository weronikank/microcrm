"""Startup checks. They run with ``migrate`` on every deploy, so the result shows in the deploy log."""

import typing as t

from django.conf import settings
from django.core.checks import CheckMessage, Info, Warning, register

# Values published in this repo (settings.py, .env.example, README.md)
PUBLISHED = {
    "",
    "dev-secret-key-change-in-production",
    "dev-salt-key-change-in-production",
    "change-me-in-production",
    "dev-api-key",
    "your-secret-key",
    "your-api-key-here",
    "your_api_key_here",
}


@register()
def published_secrets_check(app_configs: t.Any, **kwargs: t.Any) -> list[CheckMessage]:
    """Warn when production signs or encrypts with a value anyone can read. Never prints the value."""
    if settings.DEBUG:
        return []
    names = ("SECRET_KEY", "SALT_KEY", "API_KEY")
    bad = [n for n in names if getattr(settings, n) in PUBLISHED]
    if bad:
        return [Warning(f"{n} is a publicly known default. Replace it.", id="crm.W001") for n in bad]
    return [Info("SECRET_KEY, SALT_KEY and API_KEY are all private values.", id="crm.I001")]
