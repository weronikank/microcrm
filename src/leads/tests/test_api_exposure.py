"""What an anonymous visitor can reach on the API in production."""

import os
import subprocess
import sys

import pytest
from django.conf import settings
from django.test import Client

from crm.api import ApiKeyAuth, api

pytestmark = pytest.mark.django_db


def test_every_endpoint_except_health_rejects_anonymous(client: Client, settings: object) -> None:
    settings.DEBUG = False  # type: ignore[attr-defined]
    checked = 0
    for path, operations in api.get_openapi_schema()["paths"].items():
        if path == "/api/health":
            continue
        url = path
        for name in ("lead_id", "contact_id", "action_id", "city_id", "job_id", "template_id", "email_id"):
            url = url.replace("{" + name + "}", "1")
        url = url.replace("{draft_id}", "1").replace("{message_id}", "1")
        for method in operations:
            assert client.generic(method.upper(), url).status_code == 401, f"{method} {path}"
            checked += 1
    assert checked > 30


@pytest.mark.parametrize("configured", ["", "dev-api-key"])
def test_published_fallback_key_is_refused(configured: str, settings: object) -> None:
    settings.DEBUG = False  # type: ignore[attr-defined]
    settings.API_KEY = configured  # type: ignore[attr-defined]
    assert ApiKeyAuth().authenticate(None, configured) is None  # type: ignore[arg-type]


def test_real_key_still_works(settings: object) -> None:
    settings.DEBUG = False  # type: ignore[attr-defined]
    settings.API_KEY = "a-real-key"  # type: ignore[attr-defined]
    assert ApiKeyAuth().authenticate(None, "a-real-key") is True  # type: ignore[arg-type]
    assert ApiKeyAuth().authenticate(None, "wrong") is None  # type: ignore[arg-type]


def test_docs_and_schema_are_404_in_production() -> None:
    """The URLs are fixed at import time, so check them in a fresh process with DEBUG off."""
    code = (
        "from django.conf import settings\n"
        "settings.DATABASES['default'] = {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}\n"
        "import django; django.setup()\n"
        "from django.test import Client\n"
        "c = Client(raise_request_exception=False)\n"
        "for p in ('/api/docs', '/api/openapi.json', '/api/'):\n"
        "    r = c.get(p, secure=True); assert r.status_code == 404, (p, r.status_code)\n"
        "    assert b'docs' not in r.content.lower(), p\n"
        "assert c.get('/api/health', secure=True).status_code == 200\n"
    )
    env = {**os.environ, "DEBUG": "False", "DOMAIN": "testserver", "DJANGO_SETTINGS_MODULE": "crm.settings"}
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], cwd=settings.BASE_DIR, env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
