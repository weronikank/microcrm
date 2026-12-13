"""Tests for the pipeline board and moving leads between stages."""

import pytest
from django.test import Client

from leads import models

pytestmark = pytest.mark.django_db


def test_pipeline_shows_leads_in_their_columns(admin_client: Client, lead: models.Lead) -> None:
    lead.status = models.Lead.Status.CONTACTED
    lead.save()

    response = admin_client.get("/admin/leads/lead/pipeline/")

    html = response.content.decode()
    assert response.status_code == 200
    assert 'data-status="contacted"' in html
    assert lead.name in html


def test_pipeline_segment_filter(admin_client: Client, lead: models.Lead) -> None:
    lead.segment = models.Lead.Segment.SELLER
    lead.save()

    assert lead.name in admin_client.get("/admin/leads/lead/pipeline/?segment=seller").content.decode()
    assert lead.name not in admin_client.get("/admin/leads/lead/pipeline/?segment=buyer").content.decode()


def test_set_status_moves_lead(admin_client: Client, lead: models.Lead) -> None:
    response = admin_client.post(f"/admin/leads/lead/{lead.id}/set-status/", {"status": "replied"})

    assert response.status_code == 200
    assert response.json()["label"] == "Replied"
    lead.refresh_from_db()
    assert lead.status == models.Lead.Status.REPLIED


def test_set_status_rejects_unknown_status_and_get(admin_client: Client, lead: models.Lead) -> None:
    assert admin_client.post(f"/admin/leads/lead/{lead.id}/set-status/", {"status": "nope"}).status_code == 400
    assert admin_client.get(f"/admin/leads/lead/{lead.id}/set-status/").status_code == 405
