"""Dashboard callback for Django Unfold admin interface."""

import json
import typing as t
from datetime import date, timedelta

from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.models import AnonymousUser, User
from django.core.exceptions import PermissionDenied
from django.db.models import Count, F, Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from crm.globe import OFFICE, get_globe_routes
from leads.models import (
    Action,
    City,
    EmailDraft,
    EmailSent,
    GmailConnection,
    Lead,
    LeadType,
    OutreachMessage,
    ResearchJob,
    Tag,
)


def _get_leads_by_status() -> dict[str, int]:
    """Get lead counts by status."""
    stats = Lead.objects.values("status").annotate(count=Count("id"))
    return {stat["status"]: stat["count"] for stat in stats}


def _get_leads_by_temperature() -> dict[str, int]:
    """Get lead counts by temperature."""
    stats = Lead.objects.values("temperature").annotate(count=Count("id"))
    return {stat["temperature"]: stat["count"] for stat in stats}


def _get_lead_growth_data(days: int = 30) -> dict[str, t.Any]:
    """Calculate lead growth statistics over the specified period.

    Args:
        days: Number of days to look back (default: 30)

    Returns:
        Dictionary with labels (week labels) and data (lead counts per week)
    """
    end_date = timezone.now()
    start_date = end_date - timedelta(days=days)

    # Query leads created in the time period
    leads = Lead.objects.filter(created_at__gte=start_date, created_at__lte=end_date).values_list(
        "created_at", flat=True
    )

    # Group by week, storing both the date and count
    weekly_data: dict[date, int] = {}
    for created_at in leads:
        # Get the start of the week (Monday)
        week_start = created_at - timedelta(days=created_at.weekday())
        # Use date only (no time) as key
        week_key = week_start.date()
        weekly_data[week_key] = weekly_data.get(week_key, 0) + 1

    # Ensure we have all weeks in the range (even if 0)
    current_date = start_date.date()
    end_date_only = end_date.date()
    while current_date <= end_date_only:
        week_start_date = current_date - timedelta(days=current_date.weekday())
        if week_start_date not in weekly_data:
            weekly_data[week_start_date] = 0
        current_date += timedelta(days=7)

    # Sort by actual date and format labels
    sorted_weeks = sorted(weekly_data.items(), key=lambda x: x[0])

    return {
        "labels": [week[0].strftime("%b %d") for week in sorted_weeks],
        "data": [week[1] for week in sorted_weeks],
    }


def _get_upcoming_actions(days: int = 7) -> list[dict[str, t.Any]]:
    """Get upcoming actions with due dates."""
    today = timezone.now().date()
    cutoff = today + timedelta(days=days)

    # Include overdue items (past dates) and upcoming items
    actions = (
        Action.objects.filter(
            status__in=[Action.Status.PENDING, Action.Status.IN_PROGRESS],
            due_date__isnull=False,
            due_date__lte=cutoff,
        )
        .exclude(lead__status__in=[Lead.Status.CONVERTED, Lead.Status.LOST])
        .select_related("lead")
        .order_by("due_date")[:15]
    )

    result = []
    for action in actions:
        action_date = action.due_date
        if action_date is None:
            continue
        days_until = (action_date - today).days
        result.append(
            {
                "id": action.lead.id,
                "name": action.lead.name,
                "action_name": action.name,
                "due_date": action_date,
                "temperature": action.lead.temperature,
                "days_until": abs(days_until),
                "is_overdue": days_until < 0,
            }
        )

    return result


def _get_recent_leads_count(days: int = 7) -> int:
    """Get count of leads created in the last N days."""
    cutoff = timezone.now() - timedelta(days=days)
    return Lead.objects.filter(created_at__gte=cutoff).count()


def _get_top_cities(limit: int = 5) -> list[dict[str, t.Any]]:
    """Get top cities by lead count."""
    total = Lead.objects.exclude(city__isnull=True).count()
    if total == 0:
        return []

    cities = City.objects.annotate(lead_count=Count("leads")).filter(lead_count__gt=0).order_by("-lead_count")[:limit]
    base_url = reverse("admin:leads_lead_changelist")

    return [
        {
            "id": city.id,
            "name": f"{city.name}, {city.iso2}",
            "count": city.lead_count,
            "percentage": round((city.lead_count / total) * 100, 1),
            "url": f"{base_url}?city__id__exact={city.id}",
        }
        for city in cities
    ]


def _get_top_lead_types(limit: int = 5) -> list[dict[str, t.Any]]:
    """Get top lead types by count."""
    total = Lead.objects.exclude(lead_type__isnull=True).count()
    if total == 0:
        return []

    lead_types = (
        LeadType.objects.annotate(lead_count=Count("leads")).filter(lead_count__gt=0).order_by("-lead_count")[:limit]
    )
    base_url = reverse("admin:leads_lead_changelist")

    return [
        {
            "id": lt.id,
            "name": lt.name,
            "count": lt.lead_count,
            "percentage": round((lt.lead_count / total) * 100, 1),
            "url": f"{base_url}?lead_type__id__exact={lt.id}",
        }
        for lt in lead_types
    ]


def _get_leads_by_segment() -> list[dict[str, t.Any]]:
    """Get lead counts per Shannova segment (seller, buyer, partner, not set)."""
    counts = {row["segment"]: row["count"] for row in Lead.objects.values("segment").annotate(count=Count("id"))}
    total = sum(counts.values())
    base_url = reverse("admin:leads_lead_changelist")
    rows = [(value, str(label)) for value, label in Lead.Segment.choices] + [("", "Not set")]
    return [
        {
            "name": label,
            "count": counts.get(value, 0),
            "percentage": round((counts.get(value, 0) / total) * 100, 1) if total else 0,
            "url": f"{base_url}?segment__exact={value}",
        }
        for value, label in rows
        if counts.get(value, 0)
    ]


PRIORITY_THRESHOLD = 7


def _top_priority_queryset() -> t.Any:
    """Leads with priority at or above the threshold that nobody has contacted yet."""
    return Lead.objects.filter(
        priority__gte=PRIORITY_THRESHOLD,
        status__in=[Lead.Status.NEW, Lead.Status.QUALIFIED],
        do_not_contact=False,
    )


def _get_top_priority_leads(limit: int = 10) -> list[dict[str, t.Any]]:
    """Get the highest-priority leads that have not been contacted yet."""
    leads = _top_priority_queryset().order_by("-priority", "name")[:limit]
    return [
        {
            "id": lead.id,
            "name": lead.name,
            "priority": lead.priority,
            "segment": lead.get_segment_display() if lead.segment else "",
            "url": reverse("admin:leads_lead_change", args=[lead.id]),
        }
        for lead in leads
    ]


def _get_top_tags(limit: int = 10) -> list[dict[str, t.Any]]:
    """Get top tags by usage count."""
    tags = Tag.objects.annotate(lead_count=Count("leads")).filter(lead_count__gt=0).order_by("-lead_count")[:limit]
    base_url = reverse("admin:leads_lead_changelist")

    return [
        {
            "id": tag.id,
            "name": tag.name,
            "count": tag.lead_count,
            "url": f"{base_url}?tags__id__exact={tag.id}",
        }
        for tag in tags
    ]


def _get_system_health(days: int = 7) -> dict[str, t.Any]:
    """Get system health statistics.

    Args:
        days: Number of days to look back (default: 7)

    Returns:
        Dictionary with system health stats
    """
    from django_celery_results.models import TaskResult

    cutoff_date = timezone.now() - timedelta(days=days)

    # Failed tasks in the last N days
    failed_tasks = TaskResult.objects.filter(status="FAILURE", date_done__gte=cutoff_date).order_by("-date_done")

    failed_count = failed_tasks.count()
    recent_failures = [
        {
            "task_name": task.task_name.split(".")[-1] if task.task_name else "Unknown",
            "date_done": task.date_done,
            "task_id": task.task_id,
        }
        for task in failed_tasks[:5]
    ]

    # Running research jobs
    running_jobs = ResearchJob.objects.filter(
        status__in=[ResearchJob.Status.PENDING, ResearchJob.Status.RUNNING]
    ).count()

    return {
        "failed_tasks": failed_count,
        "recent_failures": recent_failures,
        "running_jobs": running_jobs,
        "days": days,
    }


def _get_system_info() -> dict[str, t.Any]:
    """Get system information."""
    db_engine = str(settings.DATABASES["default"]["ENGINE"])
    db_name = "SQLite" if "sqlite" in db_engine else "PostgreSQL"

    return {
        "version": settings.VERSION,
        "debug": settings.DEBUG,
        "database": db_name,
        "celery_eager": settings.CELERY_TASK_ALWAYS_EAGER,
    }


def _get_recent_research_jobs(limit: int = 5) -> list[dict[str, t.Any]]:
    """Get recent research jobs."""
    jobs = ResearchJob.objects.select_related("city").order_by("-created_at")[:limit]

    return [
        {
            "id": job.id,
            "city": str(job.city),
            "status": job.status,
            "leads_created": job.leads_created,
            "created_at": job.created_at,
            "completed_at": job.completed_at,
        }
        for job in jobs
    ]


def _get_chart_data() -> dict[str, t.Any]:
    """Prepare chart data for JavaScript."""
    # Status data
    status_counts = _get_leads_by_status()
    status_order = [status.value for status in Lead.Status]
    status_labels = [str(status.label) for status in Lead.Status]
    status_data = [status_counts.get(s, 0) for s in status_order]

    # Temperature data
    temp_counts = _get_leads_by_temperature()
    temp_order = ["cold", "warm", "hot"]
    temp_labels = ["Cold", "Warm", "Hot"]
    temp_data = [temp_counts.get(t, 0) for t in temp_order]

    # Growth data
    growth = _get_lead_growth_data(days=30)

    return {
        "status_labels": json.dumps(status_labels),
        "status_data": json.dumps(status_data),
        "status_urls": json.dumps(
            [f"{reverse('admin:leads_lead_changelist')}?status__exact={status.value}" for status in Lead.Status]
        ),
        "temp_labels": json.dumps(temp_labels),
        "temp_data": json.dumps(temp_data),
        "growth_labels": json.dumps(growth["labels"]),
        "growth_data": json.dumps(growth["data"]),
    }


def _get_globe_context() -> dict[str, t.Any]:
    """Office, routes and grouped cities for the lead globe."""
    routes = get_globe_routes()
    groups: dict[str, dict[str, t.Any]] = {}
    for r in routes:
        key = f"{r['city']}|{r['country']}" if r["lat"] is not None else "__none__"
        g = groups.setdefault(
            key,
            {
                "city": r["city"] if r["lat"] is not None else "Location not verified",
                "country": r["country"] if r["lat"] is not None else "",
                "is_office": r["city"] == OFFICE["city"] and r["lat"] is not None,
                "leads": [],
            },
        )
        g["leads"].append(r)
    ordered = sorted(groups.values(), key=lambda g: (not g["is_office"], g["city"] == "Location not verified"))
    return {
        "office": OFFICE,
        "cities": ordered,
        "data": {"office": OFFICE, "routes": routes},
    }


OPEN_TASK = [Action.Status.PENDING, Action.Status.IN_PROGRESS]


def _my_tasks(user: User, today: date, limit: int = 8) -> list[dict[str, t.Any]]:
    """Open tasks assigned to the user, plus unassigned ones, soonest first."""
    tasks = (
        Action.objects.filter(status__in=OPEN_TASK)
        .filter(Q(assigned_to=user) | Q(assigned_to__isnull=True))
        .select_related("lead")
        .order_by(F("due_date").asc(nulls_last=True), "created_at")[:limit]
    )
    return [
        {
            "id": task.pk,
            "name": task.name,
            "lead": task.lead.name,
            "lead_url": reverse("admin:leads_lead_change", args=[task.lead_id]),
            "url": reverse("admin:leads_action_change", args=[task.pk]),
            "done_url": reverse("dashboard_task_done", args=[task.pk]),
            "due": task.due_date,
            "overdue": bool(task.due_date and task.due_date < today),
            "due_today": task.due_date == today,
            "in_progress": task.status == Action.Status.IN_PROGRESS,
            "shared": task.assigned_to_id is None,
        }
        for task in tasks
    ]


def _my_week(user: User, today: date) -> dict[str, t.Any]:
    """Tasks done this week and emails/DMs sent per day over the last 7 days."""
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)
    mine = Action.objects.filter(assigned_to=user)
    done = mine.filter(status=Action.Status.COMPLETED, completed_at__date__gte=week_start).count()
    still_due = mine.filter(status__in=OPEN_TASK, due_date__lte=week_end).count()
    total = done + still_due
    percent = round(100 * done / total) if total else 0

    days = [today - timedelta(days=offset) for offset in range(6, -1, -1)]
    since = days[0]
    emails = EmailSent.objects.filter(sent_by=user, status=EmailSent.Status.SENT, sent_at__date__gte=since).values_list(
        "sent_at__date", flat=True
    )
    dms = OutreachMessage.objects.filter(
        sent_by=user, status=OutreachMessage.Status.SENT, sent_at__date__gte=since
    ).values_list("sent_at__date", flat=True)
    counts = dict.fromkeys(days, 0)
    for day in [*emails, *dms]:
        if day in counts:
            counts[day] += 1
    peak = max(counts.values()) or 1
    activity = [
        {
            "label": day.strftime("%a"),
            "count": counts[day],
            "height": round(100 * counts[day] / peak),
            "today": day == today,
        }
        for day in days
    ]
    return {
        "done": done,
        "total": total,
        "percent": percent,
        "ring": round(2 * 3.14159 * 52 * percent / 100, 1),
        "activity": activity,
        "sent_this_week": sum(counts[day] for day in days if day >= week_start),
    }


def _get_my_day(user: User) -> dict[str, t.Any]:
    """Everything on the dashboard that is about the signed-in user."""
    today = timezone.localdate()
    drafts_url = reverse("admin:leads_emaildraft_changelist")
    messages_url = reverse("admin:leads_outreachmessage_changelist")
    return {
        "tasks": _my_tasks(user, today),
        "add_task_url": reverse("admin:leads_action_add"),
        "all_tasks_url": reverse("admin:leads_action_changelist") + f"?assigned_to__id__exact={user.pk}",
        "week": _my_week(user, today),
        "drafts": EmailDraft.objects.filter(assigned_to=user).count(),
        "drafts_url": f"{drafts_url}?assigned_to__id__exact={user.pk}",
        "dms": OutreachMessage.objects.filter(assigned_to=user, status=OutreachMessage.Status.DRAFT).count(),
        "dms_url": f"{messages_url}?assigned_to__id__exact={user.pk}&status__exact=draft",
    }


def dashboard_callback(request: HttpRequest, context: dict[str, t.Any]) -> dict[str, t.Any]:
    """Prepare custom variables for the admin dashboard.

    This callback is called by Django Unfold to inject custom data into the
    admin index template. Only staff and superusers can access the dashboard.

    Args:
        request: The HTTP request object
        context: The existing template context

    Returns:
        Updated context dictionary with dashboard data
    """
    user = request.user

    if isinstance(user, AnonymousUser) or not user.is_staff:
        return context

    # Get statistics
    temp_counts = _get_leads_by_temperature()
    today = timezone.now().date()
    overdue = Action.objects.filter(
        status__in=[Action.Status.PENDING, Action.Status.IN_PROGRESS],
        due_date__lt=today,
    ).count()

    upcoming_actions = _get_upcoming_actions(days=7)

    # Gmail connection status
    gmail_status: dict[str, t.Any] = {
        "is_connected": False,
        "email": None,
        "connect_url": reverse("gmail_connect"),
        "disconnect_url": reverse("gmail_disconnect"),
    }
    try:
        gmail_conn = GmailConnection.objects.get(user=user)
        if gmail_conn.is_active:
            gmail_status["is_connected"] = True
            gmail_status["email"] = gmail_conn.email
    except GmailConnection.DoesNotExist:
        pass

    # Quick actions
    quick_actions = [
        {
            "title": "Add Lead",
            "url": reverse("admin:leads_lead_add"),
            "icon": "➕",
            "external": False,
        },
        {
            "title": "Draft email",
            "url": reverse("admin:leads_lead_compose"),
            "icon": "✉️",
            "external": False,
        },
        {
            "title": "Pipeline",
            "url": reverse("admin:leads_lead_pipeline"),
            "icon": "🐍",
            "external": False,
        },
        {
            "title": "All Leads",
            "url": reverse("admin:leads_lead_changelist"),
            "icon": "👥",
            "external": False,
        },
        {
            "title": "Top Priority",
            "url": reverse("admin:leads_lead_changelist") + "?o=-1",
            "icon": "⭐",
            "external": False,
        },
        {
            "title": "Actions",
            "url": reverse("admin:leads_action_changelist"),
            "icon": "📋",
            "external": False,
        },
    ]

    # Build filter URLs for quick stats
    leads_url = reverse("admin:leads_lead_changelist")
    actions_url = reverse("admin:leads_action_changelist")
    jobs_url = reverse("admin:leads_researchjob_changelist")

    context.update(
        {
            "dashboard": {
                "quick_actions": quick_actions,
                "quick_stats": {
                    "total_leads": Lead.objects.count(),
                    "total_leads_url": leads_url,
                    "recent_leads": _get_recent_leads_count(days=7),
                    "hot_leads": temp_counts.get("hot", 0),
                    "hot_leads_url": f"{leads_url}?temperature__exact=hot",
                    "warm_leads": temp_counts.get("warm", 0),
                    "warm_leads_url": f"{leads_url}?temperature__exact=warm",
                    "running_jobs": ResearchJob.objects.filter(
                        status__in=[ResearchJob.Status.PENDING, ResearchJob.Status.RUNNING]
                    ).count(),
                    "running_jobs_url": f"{jobs_url}?status__in=pending,running",
                    "completed_jobs": ResearchJob.objects.filter(status=ResearchJob.Status.COMPLETED).count(),
                    "completed_jobs_url": f"{jobs_url}?status__exact=completed",
                    "top_priority_count": _top_priority_queryset().count(),
                    "top_priority_url": (
                        f"{leads_url}?priority__gte={PRIORITY_THRESHOLD}&status__in=new,qualified&o=-1"
                    ),
                    "priority_threshold": PRIORITY_THRESHOLD,
                    "no_priority_count": Lead.objects.filter(priority__isnull=True).count(),
                    "upcoming_actions_count": len(upcoming_actions),
                    "upcoming_actions_url": f"{actions_url}?status__in=pending,in_progress",
                    "overdue_actions": overdue,
                    "overdue_actions_url": f"{actions_url}?due_date__lt={today.isoformat()}",
                },
                "charts": _get_chart_data(),
                "top_cities": _get_top_cities(limit=5),
                "top_lead_types": _get_top_lead_types(limit=5),
                "top_tags": _get_top_tags(limit=10),
                "leads_by_segment": _get_leads_by_segment(),
                "top_priority_leads": _get_top_priority_leads(limit=10),
                "globe": _get_globe_context(),
                "upcoming_actions": upcoming_actions,
                "system_health": _get_system_health(days=7),
                "system_info": _get_system_info(),
                "recent_research_jobs": _get_recent_research_jobs(limit=5),
                "gmail": gmail_status,
                "me": _get_my_day(user) if isinstance(user, User) else None,
            }
        }
    )

    return context


@require_POST
@staff_member_required
def task_done_view(request: HttpRequest, pk: int) -> HttpResponse:
    """Tick a task off from the dashboard (yours, unassigned, or any if superuser)."""
    task = get_object_or_404(Action, pk=pk)
    user = request.user
    if task.assigned_to_id not in (None, user.pk) and not user.is_superuser:
        raise PermissionDenied
    if task.status in OPEN_TASK:
        task.status = Action.Status.COMPLETED
        task.completed_at = timezone.now()
        if task.assigned_to_id is None and isinstance(user, User):
            task.assigned_to = user
        task.save(update_fields=["status", "completed_at", "assigned_to", "updated_at"])
    return redirect(reverse("admin:index") + "#my-tasks")
