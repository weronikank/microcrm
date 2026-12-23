"""What an anonymous visitor can reach on the API in production."""

import base64
import hashlib
import hmac
import json
import os
import subprocess
import sys

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client

from crm.api import ApiKeyAuth, api
from crm.checks import published_secrets_check
from leads.models import UserApiToken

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
        "r = c.get('/api/health', secure=True); assert r.status_code == 200\n"
        "assert 'max-age=31536000' in r['Strict-Transport-Security']\n"
        "assert c.get('/api/leads/').status_code == 403\n"
    )
    env = {**os.environ, "DEBUG": "False", "DOMAIN": "testserver", "DJANGO_SETTINGS_MODULE": "crm.settings"}
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], cwd=settings.BASE_DIR, env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr


def test_valid_token_and_key_are_refused_over_plain_http(client: Client, settings: object) -> None:
    settings.DEBUG = False  # type: ignore[attr-defined]
    settings.API_REQUIRE_HTTPS = True  # type: ignore[attr-defined]
    settings.API_KEY = "a-real-key"  # type: ignore[attr-defined]
    user = User.objects.create_superuser("wer", password="x")  # noqa: S106
    _, token = UserApiToken.issue(user, "laptop")
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}

    for auth in ({"Authorization": f"Bearer {token}"}, {"X-API-Key": "a-real-key"}):
        assert client.get("/api/leads/", headers=auth).status_code == 403
        assert client.get("/api/leads/", headers=auth, secure=True).status_code == 200
    bearer = {"Authorization": f"Bearer {token}"}
    for path in ("/mcp", "/mcp/"):
        assert client.post(path, ping, content_type="application/json", headers=bearer).status_code == 403
        assert client.post(path, ping, content_type="application/json", headers=bearer, secure=True).status_code == 200
    assert client.get("/api/health").status_code == 200


def test_token_is_stored_only_as_a_hash() -> None:
    row, token = UserApiToken.issue(User.objects.create_user("w"), "laptop")
    assert token not in [str(v) for v in UserApiToken.objects.filter(pk=row.pk).values().get().values()]
    assert row.token_hash == UserApiToken.hash_token(token)


def test_stored_hash_cannot_be_used_as_a_token(client: Client, settings: object) -> None:
    settings.DEBUG = False  # type: ignore[attr-defined]
    row, _ = UserApiToken.issue(User.objects.create_superuser("w", password="x"), "laptop")  # noqa: S106
    assert client.get("/api/leads/", headers={"Authorization": f"Bearer {row.token_hash}"}).status_code == 401


def _jwt(alg: str, claims: dict[str, object], secret: str) -> str:
    """Forge a JSON Web Token the way jwt.io does."""

    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    body = ".".join(b64(json.dumps(p, separators=(",", ":")).encode()) for p in ({"alg": alg, "typ": "JWT"}, claims))
    signature = b"" if alg == "none" else hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()
    return f"{body}.{b64(signature)}"


@pytest.mark.parametrize("alg", ["HS256", "none"])
@pytest.mark.parametrize("secret", ["a-string-secret-at-least-256-bits-long", settings.SECRET_KEY])
def test_forged_admin_jwt_gets_nowhere(client: Client, settings: object, alg: str, secret: str) -> None:
    """Even one naming a real superuser, and even signed with our own SECRET_KEY."""
    settings.DEBUG = False  # type: ignore[attr-defined]
    boss = User.objects.create_superuser("boss", password="x")  # noqa: S106
    for sub in ("1234567890", str(boss.pk), "boss"):
        token = _jwt(alg, {"sub": sub, "name": "John Doe", "admin": True, "iat": 1516239022}, secret)
        bearer = {"Authorization": f"Bearer {token}"}
        for headers in (bearer, {"X-API-Key": token}):
            assert client.get("/api/leads/", headers=headers, secure=True).status_code == 401
            assert client.get("/api/contacts/", headers=headers, secure=True).status_code == 401
        mcp = client.post("/mcp", {"method": "ping"}, content_type="application/json", headers=bearer, secure=True)
        assert mcp.status_code == 401
        client.cookies["sessionid"] = token
        page = client.get("/admin/leads/lead/", headers=bearer, secure=True)
        assert page.status_code == 302 and "login" in page["Location"]


def test_startup_check_flags_published_secrets_without_printing_them(settings: object) -> None:
    settings.DEBUG = False  # type: ignore[attr-defined]
    settings.SECRET_KEY = "dev-secret-key-change-in-production"  # type: ignore[attr-defined]  # noqa: S105
    settings.SALT_KEY = settings.API_KEY = "private-value"  # type: ignore[attr-defined]
    found = published_secrets_check(None)
    assert [m.id for m in found] == ["crm.W001"] and "SECRET_KEY" in found[0].msg
    assert "dev-secret" not in found[0].msg
    settings.SECRET_KEY = "another-private-value"  # type: ignore[attr-defined]  # noqa: S105
    assert [m.id for m in published_secrets_check(None)] == ["crm.I001"]
