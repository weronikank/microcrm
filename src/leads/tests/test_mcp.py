import json
import typing as t

import pytest
from django.contrib.auth.models import Permission, User
from django.test import Client

from leads.models import Action, Lead, UserApiToken

pytestmark = pytest.mark.django_db


@pytest.fixture
def token() -> str:
    user = User.objects.create_user("jay", "jay@example.com", "pw", is_staff=True, first_name="Jay")
    user.user_permissions.set(Permission.objects.filter(content_type__app_label="leads"))
    _, plaintext = UserApiToken.issue(user, "claude")
    return plaintext


def rpc(client: Client, tok: str | None, method: str, params: dict[str, t.Any] | None = None, msg_id: int = 1) -> t.Any:
    headers = {"Authorization": f"Bearer {tok}"} if tok else {}
    body = {"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params or {}}
    return client.post("/mcp", data=json.dumps(body), content_type="application/json", headers=headers)


def call(client: Client, tok: str, tool: str, **args: t.Any) -> dict[str, t.Any]:
    res = rpc(client, tok, "tools/call", {"name": tool, "arguments": args}).json()["result"]
    return t.cast(dict[str, t.Any], res)


def test_requires_token(client: Client) -> None:
    res = rpc(client, None, "tools/list")
    assert res.status_code == 401
    assert "Bearer" in res["WWW-Authenticate"]
    assert rpc(client, "mcrm_wrong", "tools/list").status_code == 401


def test_initialize_and_list(client: Client, token: str) -> None:
    init = rpc(client, token, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}}).json()
    assert init["result"]["protocolVersion"] == "2025-06-18"
    assert "tools" in init["result"]["capabilities"]
    note = client.post(
        "/mcp",
        data=json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    assert note.status_code == 202
    names = {tool["name"] for tool in rpc(client, token, "tools/list").json()["result"]["tools"]}
    assert {"search_leads", "update_lead", "add_note", "create_lead", "create_action"} <= names
    assert not any("delete" in n or "send" in n for n in names)


def test_search_update_note_and_actions(client: Client, token: str) -> None:
    lead = Lead.objects.create(name="Kirby Healy", priority=9, segment="partner")
    found = call(client, token, "search_leads", query="kirby")["structuredContent"]
    assert found["leads"][0]["id"] == lead.pk

    res = call(
        client, token, "update_lead", lead_id=lead.pk, status="Contacted", priority=8, city="Dublin", country="Ireland"
    )
    assert not res.get("isError"), res
    lead.refresh_from_db()
    assert (lead.status, lead.priority, lead.city.name) == ("contacted", 8, "Dublin")  # type: ignore[union-attr]
    assert lead.history.first().history_user.username == "jay"  # type: ignore[union-attr]

    call(client, token, "add_note", lead_id=lead.pk, text="Spoke to John, send pricing")
    lead.refresh_from_db()
    assert "Spoke to John" in lead.notes and "Jay via Claude" in lead.notes

    act = call(client, token, "create_action", lead_id=lead.pk, name="Send pricing", due_date="2026-12-10")
    assert Action.objects.get(pk=act["structuredContent"]["action_id"]).due_date.isoformat() == "2026-12-10"  # type: ignore[union-attr]


def test_errors_are_reported_to_the_model(client: Client, token: str) -> None:
    lead = Lead.objects.create(name="X")
    bad = call(client, token, "update_lead", lead_id=lead.pk, status="Banana")
    assert bad["isError"] and "Unknown status" in bad["content"][0]["text"]
    assert call(client, token, "get_lead", lead_id=999999)["isError"]
    dup = call(client, token, "create_lead", name="x")["structuredContent"]
    assert dup["created"] is False


def test_permissions_respected(client: Client) -> None:
    user = User.objects.create_user("viewer", "v@example.com", "pw", is_staff=True)
    user.user_permissions.set(Permission.objects.filter(codename="view_lead"))
    _, tok = UserApiToken.issue(user, "claude")
    lead = Lead.objects.create(name="Y")
    res = call(client, tok, "update_lead", lead_id=lead.pk, priority=5)
    assert res["isError"] and "permission" in res["content"][0]["text"]
