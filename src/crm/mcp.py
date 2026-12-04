"""Remote MCP server so Claude can read and update the CRM as a custom connector.

Transport: MCP Streamable HTTP, stateless, JSON responses only (no SSE stream), at ``/mcp``.
Auth: a personal API token (admin → API Tokens) sent as ``Authorization: Bearer <token>``.
Every call acts as that token's user, is limited by that user's Django permissions, and is
recorded in the lead's history under their name.

Deliberately left out: deleting anything, sending email or DMs, do-not-contact changes.
"""

import datetime as dt
import json
import typing as t
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from leads.models import Action, City, Lead, UserApiToken

SUPPORTED_VERSIONS = ("2025-03-26", "2025-06-18", "2025-11-25")
DEFAULT_VERSION = "2025-06-18"
MAX_RESULTS = 50

INSTRUCTIONS = (
    "Nova CRM: Shannova's lead pipeline (data sellers = companies in liquidation, data buyers = AI companies "
    "and banks, channel partners = insolvency firms). Search before creating a lead to avoid duplicates. "
    "Priority is 1-10 (7+ is top priority). Prefer add_note over rewriting notes. Nothing here sends messages."
)


class ToolError(Exception):
    """A tool failed in a way the model should see and can fix (bad id, missing permission, bad value)."""


# ---------------------------------------------------------------------------------------------- helpers


def _authenticate(request: HttpRequest) -> User | None:
    header = request.headers.get("Authorization", "")
    if not header.lower().startswith("bearer "):
        return None
    token = header[7:].strip()
    row = (
        UserApiToken.objects.select_related("user")
        .filter(token_hash=UserApiToken.hash_token(token), revoked_at__isnull=True, user__is_active=True)
        .first()
    )
    if row is None or not row.user.is_staff:
        return None
    UserApiToken.objects.filter(pk=row.pk).update(last_used_at=timezone.now())
    return row.user


def _need(user: User, perm: str) -> None:
    if not user.has_perm(perm):
        raise ToolError(f"Your CRM account doesn't have the '{perm}' permission.")


def _choice(value: t.Any, choices: t.Any, field: str) -> str:
    """Accept a stored value or its label, case-insensitively."""
    text = str(value).strip().lower()
    for stored, label in choices:
        if text in (str(stored).lower(), str(label).lower()):
            return str(stored)
    allowed = ", ".join(f"{s} ({lbl})" for s, lbl in choices)
    raise ToolError(f"Unknown {field} '{value}'. Use one of: {allowed}.")


def _priority(value: t.Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        p = int(value)
    except (TypeError, ValueError) as exc:
        raise ToolError("priority must be a whole number from 1 to 10") from exc
    if not 1 <= p <= 10:
        raise ToolError("priority must be from 1 to 10")
    return p


def _date(value: t.Any, field: str) -> dt.date | None:
    if value in (None, ""):
        return None
    try:
        return dt.date.fromisoformat(str(value))
    except ValueError as exc:
        raise ToolError(f"{field} must be a date like 2026-12-31") from exc


def _get_lead(lead_id: t.Any) -> Lead:
    try:
        return Lead.objects.select_related("city", "lead_type").get(pk=int(lead_id))
    except (Lead.DoesNotExist, TypeError, ValueError) as exc:
        raise ToolError(f"No lead with id {lead_id}. Use search_leads to find it.") from exc


def _lead_brief(lead: Lead) -> dict[str, t.Any]:
    return {
        "id": lead.pk,
        "name": lead.name,
        "status": lead.get_status_display(),
        "priority": lead.priority,
        "segment": lead.get_segment_display() if lead.segment else None,
        "temperature": lead.get_temperature_display(),
        "city": f"{lead.city.name}, {lead.city.country}" if lead.city else None,
        "last_contact": lead.last_contact.isoformat() if lead.last_contact else None,
        "do_not_contact": lead.do_not_contact,
    }


def _admin_url(request: HttpRequest, lead: Lead) -> str:
    return request.build_absolute_uri(f"/{settings.ADMIN_URL}leads/lead/{lead.pk}/change/")


def _city(name: str, country: str) -> City:
    city = City.objects.filter(name__iexact=name, country__iexact=country).first()
    if city:
        return city
    iso2 = (City.objects.filter(country__iexact=country).values_list("iso2", flat=True).first() or "")[:2]
    return City.objects.create(name=name, country=country, iso2=iso2.upper())


def _save(lead: Lead, user: User) -> None:
    lead._history_user = user  # type: ignore[attr-defined]  # simple_history reads this
    lead.save()


# ------------------------------------------------------------------------------------------------ tools


def tool_crm_summary(request: HttpRequest, user: User, args: dict[str, t.Any]) -> dict[str, t.Any]:
    """Pipeline counts and the top-priority leads nobody has contacted yet."""
    _need(user, "leads.view_lead")
    by_status = {
        Lead.Status(row["status"]).label: row["n"] for row in Lead.objects.values("status").annotate(n=Count("id"))
    }
    by_segment = {
        (Lead.Segment(row["segment"]).label if row["segment"] else "No segment"): row["n"]
        for row in Lead.objects.values("segment").annotate(n=Count("id"))
    }
    top = Lead.objects.filter(
        priority__gte=7, status__in=[Lead.Status.NEW, Lead.Status.QUALIFIED], do_not_contact=False
    ).order_by("-priority", "name")[:15]
    due = Action.objects.filter(
        status__in=[Action.Status.PENDING, Action.Status.IN_PROGRESS], due_date__lte=timezone.localdate()
    ).count()
    return {
        "total_leads": Lead.objects.count(),
        "by_status": by_status,
        "by_segment": by_segment,
        "actions_due_or_overdue": due,
        "top_priority_not_contacted": [_lead_brief(lead) for lead in top],
    }


def tool_search_leads(request: HttpRequest, user: User, args: dict[str, t.Any]) -> dict[str, t.Any]:
    """Find leads by text and filters."""
    _need(user, "leads.view_lead")
    qs = Lead.objects.select_related("city")
    if q := str(args.get("query") or "").strip():
        qs = qs.filter(
            Q(name__icontains=q)
            | Q(company__icontains=q)
            | Q(email__icontains=q)
            | Q(notes__icontains=q)
            | Q(liquidator__icontains=q)
            | Q(cro_number__icontains=q)
        )
    if args.get("status"):
        qs = qs.filter(status=_choice(args["status"], Lead.Status.choices, "status"))
    if args.get("segment"):
        qs = qs.filter(segment=_choice(args["segment"], Lead.Segment.choices, "segment"))
    if args.get("min_priority") not in (None, ""):
        qs = qs.filter(priority__gte=_priority(args["min_priority"]))
    if args.get("city"):
        qs = qs.filter(city__name__icontains=str(args["city"]))
    limit = max(1, min(MAX_RESULTS, int(args.get("limit") or 20)))
    total = qs.count()
    rows = qs.order_by("-priority", "name")[:limit]
    return {"total_matches": total, "showing": len(rows), "leads": [_lead_brief(lead) for lead in rows]}


def tool_get_lead(request: HttpRequest, user: User, args: dict[str, t.Any]) -> dict[str, t.Any]:
    """Everything about one lead, with its open actions."""
    _need(user, "leads.view_lead")
    lead = _get_lead(args.get("lead_id"))
    actions = lead.actions.exclude(status__in=[Action.Status.COMPLETED, Action.Status.CANCELLED])
    return {
        **_lead_brief(lead),
        "company": lead.company,
        "email": lead.email,
        "phone": lead.phone,
        "website": lead.website,
        "linkedin": lead.linkedin,
        "lead_type": lead.lead_type.name if lead.lead_type else None,
        "source": lead.source,
        "value": str(lead.value) if lead.value is not None else None,
        "liquidator": lead.liquidator,
        "liquidation_date": lead.liquidation_date.isoformat() if lead.liquidation_date else None,
        "cro_number": lead.cro_number,
        "tags": [tag.name for tag in lead.tags.all()],
        "notes": lead.notes,
        "open_actions": [
            {"id": a.pk, "name": a.name, "status": a.get_status_display(), "due_date": str(a.due_date or "")}
            for a in actions
        ],
        "admin_url": _admin_url(request, lead),
    }


UPDATABLE_TEXT = ("company", "email", "phone", "website", "linkedin", "source", "liquidator", "cro_number")


CHOICE_FIELDS: tuple[tuple[str, t.Any], ...] = (
    ("status", Lead.Status.choices),
    ("segment", Lead.Segment.choices),
    ("temperature", Lead.Temperature.choices),
)


def _apply_value(lead: Lead, args: dict[str, t.Any]) -> None:
    try:
        lead.value = None if args["value"] in (None, "") else Decimal(str(args["value"]))
    except InvalidOperation as exc:
        raise ToolError("value must be a number") from exc


def _apply_city(lead: Lead, args: dict[str, t.Any]) -> None:
    if not args.get("country"):
        raise ToolError("Give country together with city.")
    lead.city = _city(str(args["city"]).strip(), str(args["country"]).strip())


def _apply_fields(lead: Lead, args: dict[str, t.Any]) -> list[str]:
    changed: list[str] = []
    for field, choices in CHOICE_FIELDS:
        if args.get(field) not in (None, ""):
            setattr(lead, field, _choice(args[field], choices, field))
            changed.append(field)
    if "priority" in args:
        lead.priority = _priority(args["priority"])
        changed.append("priority")
    for field in UPDATABLE_TEXT:
        if args.get(field) is not None:
            setattr(lead, field, str(args[field]).strip())
            changed.append(field)
    for field in ("liquidation_date", "last_contact"):
        if field in args:
            setattr(lead, field, _date(args[field], field))
            changed.append(field)
    if "value" in args:
        _apply_value(lead, args)
        changed.append("value")
    if args.get("city"):
        _apply_city(lead, args)
        changed.append("city")
    return changed


def tool_update_lead(request: HttpRequest, user: User, args: dict[str, t.Any]) -> dict[str, t.Any]:
    """Change fields on a lead. Only the fields given are touched."""
    _need(user, "leads.change_lead")
    lead = _get_lead(args.get("lead_id"))
    changed = _apply_fields(lead, args)
    if not changed:
        raise ToolError("Nothing to change: pass at least one field.")
    lead.full_clean(exclude=["ticketing_platforms", "merged_external_refs", "merged_identities"])
    _save(lead, user)
    return {"updated": changed, "lead": _lead_brief(lead), "admin_url": _admin_url(request, lead)}


def tool_add_note(request: HttpRequest, user: User, args: dict[str, t.Any]) -> dict[str, t.Any]:
    """Append a dated, signed note to a lead (existing notes are kept)."""
    _need(user, "leads.change_lead")
    lead = _get_lead(args.get("lead_id"))
    text = str(args.get("text") or "").strip()
    if not text:
        raise ToolError("text is empty")
    who = user.get_full_name() or user.get_username()
    stamp = timezone.localtime().strftime("%Y-%m-%d %H:%M")
    lead.notes = (lead.notes.rstrip() + "\n\n" if lead.notes.strip() else "") + f"[{stamp} · {who} via Claude] {text}"
    _save(lead, user)
    return {"lead_id": lead.pk, "name": lead.name, "added": text}


def tool_create_lead(request: HttpRequest, user: User, args: dict[str, t.Any]) -> dict[str, t.Any]:
    """Create a lead, unless one with the same name already exists."""
    _need(user, "leads.add_lead")
    name = str(args.get("name") or "").strip()
    if not name:
        raise ToolError("name is required")
    existing = Lead.objects.filter(name__iexact=name).first()
    if existing:
        return {
            "created": False,
            "reason": "A lead with this name already exists. Use update_lead or add_note on it instead.",
            "lead": _lead_brief(existing),
        }
    lead = Lead(name=name, source=str(args.get("source") or "Claude"))
    _apply_fields(lead, args)
    if args.get("notes"):
        lead.notes = str(args["notes"]).strip()
    _save(lead, user)
    return {"created": True, "lead": _lead_brief(lead), "admin_url": _admin_url(request, lead)}


def tool_list_actions(request: HttpRequest, user: User, args: dict[str, t.Any]) -> dict[str, t.Any]:
    """Open follow-up actions (tasks), soonest first."""
    _need(user, "leads.view_action")
    qs = Action.objects.select_related("lead")
    if args.get("lead_id"):
        qs = qs.filter(lead_id=_get_lead(args["lead_id"]).pk)
    if not args.get("include_done"):
        qs = qs.exclude(status__in=[Action.Status.COMPLETED, Action.Status.CANCELLED])
    if args.get("due_before"):
        qs = qs.filter(due_date__lte=_date(args["due_before"], "due_before"))
    rows = qs[:MAX_RESULTS]
    return {
        "actions": [
            {
                "id": a.pk,
                "name": a.name,
                "lead": {"id": a.lead_id, "name": a.lead.name},
                "status": a.get_status_display(),
                "due_date": a.due_date.isoformat() if a.due_date else None,
                "notes": a.notes,
            }
            for a in rows
        ]
    }


def tool_create_action(request: HttpRequest, user: User, args: dict[str, t.Any]) -> dict[str, t.Any]:
    """Add a follow-up task to a lead."""
    _need(user, "leads.add_action")
    lead = _get_lead(args.get("lead_id"))
    name = str(args.get("name") or "").strip()
    if not name:
        raise ToolError("name is required")
    action = Action(
        lead=lead, name=name, notes=str(args.get("notes") or ""), due_date=_date(args.get("due_date"), "due_date")
    )
    action._history_user = user  # type: ignore[attr-defined]
    action.save()
    return {"action_id": action.pk, "lead": lead.name, "name": name, "due_date": str(action.due_date or "")}


def tool_complete_action(request: HttpRequest, user: User, args: dict[str, t.Any]) -> dict[str, t.Any]:
    """Mark a follow-up task as done."""
    _need(user, "leads.change_action")
    try:
        action = Action.objects.select_related("lead").get(pk=int(args.get("action_id")))  # type: ignore[arg-type]
    except (Action.DoesNotExist, TypeError, ValueError) as exc:
        raise ToolError(f"No action with id {args.get('action_id')}") from exc
    action.status = Action.Status.COMPLETED
    action.completed_at = timezone.now()
    action._history_user = user  # type: ignore[attr-defined]
    action.save()
    return {"action_id": action.pk, "lead": action.lead.name, "status": "Completed"}


STATUS_ENUM = [label for _, label in Lead.Status.choices]
SEGMENT_ENUM = [label for _, label in Lead.Segment.choices]
LEAD_FIELDS: dict[str, t.Any] = {
    "status": {"type": "string", "description": f"One of: {', '.join(STATUS_ENUM)}"},
    "priority": {"type": ["integer", "null"], "minimum": 1, "maximum": 10, "description": "1-10; 7+ is top priority"},
    "segment": {"type": "string", "description": f"One of: {', '.join(SEGMENT_ENUM)}"},
    "temperature": {"type": "string", "description": "Cold, Warm or Hot"},
    "company": {"type": "string"},
    "email": {"type": "string"},
    "phone": {"type": "string"},
    "website": {"type": "string"},
    "linkedin": {"type": "string"},
    "source": {"type": "string"},
    "liquidator": {"type": "string", "description": "Liquidator name and firm"},
    "liquidation_date": {"type": ["string", "null"], "description": "YYYY-MM-DD"},
    "cro_number": {"type": "string", "description": "Irish Companies Registration Office number"},
    "last_contact": {"type": ["string", "null"], "description": "YYYY-MM-DD"},
    "value": {"type": ["number", "null"], "description": "Estimated deal value"},
    "city": {"type": "string", "description": "City name; give country too"},
    "country": {"type": "string"},
}

TOOLS: dict[str, dict[str, t.Any]] = {
    "crm_summary": {
        "fn": tool_crm_summary,
        "title": "Pipeline summary",
        "description": "Counts by status and segment, actions due, and the top-priority leads not yet contacted.",
        "schema": {"type": "object", "properties": {}},
        "read_only": True,
    },
    "search_leads": {
        "fn": tool_search_leads,
        "title": "Search leads",
        "description": "Find leads by name, company, email, notes, liquidator or CRO number, with optional filters.",
        "schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "status": {"type": "string", "description": f"One of: {', '.join(STATUS_ENUM)}"},
                "segment": {"type": "string", "description": f"One of: {', '.join(SEGMENT_ENUM)}"},
                "min_priority": {"type": "integer", "minimum": 1, "maximum": 10},
                "city": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": MAX_RESULTS, "default": 20},
            },
        },
        "read_only": True,
    },
    "get_lead": {
        "fn": tool_get_lead,
        "title": "Get lead",
        "description": "All fields, notes and open actions for one lead.",
        "schema": {"type": "object", "properties": {"lead_id": {"type": "integer"}}, "required": ["lead_id"]},
        "read_only": True,
    },
    "update_lead": {
        "fn": tool_update_lead,
        "title": "Update lead",
        "description": "Change fields on a lead. Only the fields you pass change. Use add_note for notes.",
        "schema": {
            "type": "object",
            "properties": {"lead_id": {"type": "integer"}, **LEAD_FIELDS},
            "required": ["lead_id"],
        },
        "read_only": False,
    },
    "add_note": {
        "fn": tool_add_note,
        "title": "Add note to lead",
        "description": "Append a dated note to a lead, signed with your name. Existing notes are kept.",
        "schema": {
            "type": "object",
            "properties": {"lead_id": {"type": "integer"}, "text": {"type": "string"}},
            "required": ["lead_id", "text"],
        },
        "read_only": False,
    },
    "create_lead": {
        "fn": tool_create_lead,
        "title": "Create lead",
        "description": "Create a new lead. Returns the existing lead instead if one has the same name.",
        "schema": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "notes": {"type": "string"}, **LEAD_FIELDS},
            "required": ["name"],
        },
        "read_only": False,
    },
    "list_actions": {
        "fn": tool_list_actions,
        "title": "List follow-up actions",
        "description": "Open follow-up tasks, soonest first; optionally for one lead or due before a date.",
        "schema": {
            "type": "object",
            "properties": {
                "lead_id": {"type": "integer"},
                "due_before": {"type": "string", "description": "YYYY-MM-DD"},
                "include_done": {"type": "boolean", "default": False},
            },
        },
        "read_only": True,
    },
    "create_action": {
        "fn": tool_create_action,
        "title": "Create follow-up action",
        "description": "Add a follow-up task to a lead, with an optional due date.",
        "schema": {
            "type": "object",
            "properties": {
                "lead_id": {"type": "integer"},
                "name": {"type": "string"},
                "due_date": {"type": "string", "description": "YYYY-MM-DD"},
                "notes": {"type": "string"},
            },
            "required": ["lead_id", "name"],
        },
        "read_only": False,
    },
    "complete_action": {
        "fn": tool_complete_action,
        "title": "Complete follow-up action",
        "description": "Mark a follow-up task as done.",
        "schema": {"type": "object", "properties": {"action_id": {"type": "integer"}}, "required": ["action_id"]},
        "read_only": False,
    },
}


def _tool_list() -> list[dict[str, t.Any]]:
    return [
        {
            "name": name,
            "title": spec["title"],
            "description": spec["description"],
            "inputSchema": spec["schema"],
            "annotations": {
                "title": spec["title"],
                "readOnlyHint": spec["read_only"],
                "destructiveHint": False,
                "idempotentHint": spec["read_only"],
                "openWorldHint": False,
            },
        }
        for name, spec in TOOLS.items()
    ]


# --------------------------------------------------------------------------------------------- protocol


def _result(msg_id: t.Any, result: dict[str, t.Any]) -> dict[str, t.Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _error(msg_id: t.Any, code: int, message: str) -> dict[str, t.Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _call_tool(request: HttpRequest, user: User, msg_id: t.Any, params: dict[str, t.Any]) -> dict[str, t.Any]:
    name = params.get("name")
    spec = TOOLS.get(str(name))
    if spec is None:
        return _error(msg_id, -32602, f"Unknown tool: {name}")
    args = params.get("arguments") or {}
    if not isinstance(args, dict):
        return _error(msg_id, -32602, "arguments must be an object")
    try:
        with transaction.atomic():
            data = spec["fn"](request, user, args)
    except ToolError as exc:
        return _result(msg_id, {"content": [{"type": "text", "text": str(exc)}], "isError": True})
    except Exception as exc:  # noqa: BLE001 - report validation and data errors back to the model
        messages = getattr(exc, "message_dict", None) or str(exc)
        text = f"Could not do that: {messages}"
        return _result(msg_id, {"content": [{"type": "text", "text": text}], "isError": True})
    content = [{"type": "text", "text": json.dumps(data, default=str)}]
    return _result(msg_id, {"content": content, "structuredContent": data})


def _handle(request: HttpRequest, user: User, msg: t.Any) -> dict[str, t.Any] | None:
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
        return _error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid request")
    method, msg_id, params = msg["method"], msg.get("id"), msg.get("params") or {}
    if "id" not in msg:  # notification
        return None
    if method == "initialize":
        asked = str(params.get("protocolVersion") or "")
        return _result(
            msg_id,
            {
                "protocolVersion": asked if asked in SUPPORTED_VERSIONS else DEFAULT_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "nova-crm", "title": settings.SITE_NAME, "version": str(settings.VERSION)},
                "instructions": INSTRUCTIONS,
            },
        )
    if method == "ping":
        return _result(msg_id, {})
    if method == "tools/list":
        return _result(msg_id, {"tools": _tool_list()})
    if method == "tools/call":
        return _call_tool(request, user, msg_id, params)
    return _error(msg_id, -32601, f"Method not found: {method}")


@csrf_exempt
def mcp_view(request: HttpRequest) -> HttpResponse:
    """Streamable HTTP endpoint (POST only; this server never opens an SSE stream)."""
    if request.method != "POST":
        response = HttpResponse(status=405)
        response["Allow"] = "POST"
        return response
    user = _authenticate(request)
    if user is None:
        response = JsonResponse(
            _error(None, -32001, "Send a valid personal API token as 'Authorization: Bearer <token>'"), status=401
        )
        response["WWW-Authenticate"] = 'Bearer realm="nova-crm"'
        return response
    try:
        payload = json.loads(request.body or b"null")
    except json.JSONDecodeError:
        return JsonResponse(_error(None, -32700, "Parse error"), status=400)
    if isinstance(payload, list):
        replies = [r for r in (_handle(request, user, m) for m in payload) if r is not None]
        return JsonResponse(replies, safe=False) if replies else HttpResponse(status=202)
    reply = _handle(request, user, payload)
    return JsonResponse(reply) if reply is not None else HttpResponse(status=202)
