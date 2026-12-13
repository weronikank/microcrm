"""Tests for the personal part of the dashboard: tasks, week progress and ticking tasks off."""

from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone

from crm.dashboard import _get_my_day
from leads import models

pytestmark = pytest.mark.django_db


@pytest.fixture
def me(admin_user: User) -> User:
    return admin_user


@pytest.fixture
def other() -> User:
    return User.objects.create_user("jaymin", password="x", is_staff=True)


def test_my_tasks_show_mine_and_shared_but_not_others(lead: models.Lead, me: User, other: User) -> None:
    today = timezone.localdate()
    models.Action.objects.create(lead=lead, name="Mine", assigned_to=me, due_date=today)
    models.Action.objects.create(lead=lead, name="Shared")
    models.Action.objects.create(lead=lead, name="Theirs", assigned_to=other)
    models.Action.objects.create(lead=lead, name="Done", assigned_to=me, status=models.Action.Status.COMPLETED)

    names = [task["name"] for task in _get_my_day(me)["tasks"]]

    assert names == ["Mine", "Shared"]


def test_week_progress_counts_done_and_due(lead: models.Lead, me: User) -> None:
    today = timezone.localdate()
    models.Action.objects.create(
        lead=lead, name="Done", assigned_to=me, status=models.Action.Status.COMPLETED, completed_at=timezone.now()
    )
    models.Action.objects.create(lead=lead, name="Due", assigned_to=me, due_date=today)

    week = _get_my_day(me)["week"]

    assert (week["done"], week["total"], week["percent"]) == (1, 2, 50)
    assert len(week["activity"]) == 7


def test_activity_counts_my_sent_emails(lead: models.Lead, me: User, other: User) -> None:
    now = timezone.now()
    for user in (me, me, other):
        models.EmailSent.objects.create(
            lead=lead,
            subject="s",
            body="b",
            to=["a@example.com"],
            status=models.EmailSent.Status.SENT,
            sent_by=user,
            sent_at=now,
        )
    models.EmailSent.objects.create(
        lead=lead,
        subject="s",
        body="b",
        to=["a@example.com"],
        status=models.EmailSent.Status.SENT,
        sent_by=me,
        sent_at=now - timedelta(days=10),
    )

    activity = _get_my_day(me)["week"]["activity"]

    assert activity[-1]["today"] is True
    assert activity[-1]["count"] == 2
    assert sum(day["count"] for day in activity) == 2


def test_dashboard_shows_my_tasks(admin_client: Client, lead: models.Lead, me: User) -> None:
    models.Action.objects.create(lead=lead, name="Call the liquidator", assigned_to=me)

    html = admin_client.get("/admin/").content.decode()

    assert "Your tasks" in html
    assert "Call the liquidator" in html


def test_tick_off_my_task(admin_client: Client, lead: models.Lead, me: User) -> None:
    task = models.Action.objects.create(lead=lead, name="Shared task")

    response = admin_client.post(f"/dashboard/tasks/{task.pk}/done/")

    assert response.status_code == 302
    task.refresh_from_db()
    assert task.status == models.Action.Status.COMPLETED
    assert task.completed_at is not None
    assert task.assigned_to == me


def test_cannot_tick_off_someone_elses_task(lead: models.Lead, other: User) -> None:
    owner = User.objects.create_user("owner", password="x", is_staff=True)
    task = models.Action.objects.create(lead=lead, name="Not yours", assigned_to=owner)
    client = Client()
    client.force_login(other)

    response = client.post(f"/dashboard/tasks/{task.pk}/done/")

    assert response.status_code == 403
    task.refresh_from_db()
    assert task.status == models.Action.Status.PENDING


def test_tick_off_needs_post(admin_client: Client, lead: models.Lead) -> None:
    task = models.Action.objects.create(lead=lead, name="Task")
    assert admin_client.get(f"/dashboard/tasks/{task.pk}/done/").status_code == 405
