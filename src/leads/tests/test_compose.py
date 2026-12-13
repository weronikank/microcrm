"""Tests for the Draft new email page and template personalisation."""

import pytest
from django.test import Client

from leads import models
from leads.service import render_email_template

pytestmark = pytest.mark.django_db


def test_compose_page_lists_leads_without_a_selection(admin_client: Client, lead: models.Lead) -> None:
    response = admin_client.get("/admin/leads/lead/compose/")

    html = response.content.decode()
    assert response.status_code == 200
    assert "Pick a lead" in html
    assert lead.name in html


def test_compose_with_lead_prefills_address_template_and_back_link(admin_client: Client, lead: models.Lead) -> None:
    lead.segment = models.Lead.Segment.SELLER
    lead.save()
    template = models.EmailTemplate.objects.create(name="Data seller 1 - First", subject="Hi", body="Hello")
    models.Contact.objects.create(lead=lead, name="Ann Byrne", email="ann@example.com", is_primary=True)

    html = admin_client.get(f"/admin/leads/lead/compose/?segment=seller&lead={lead.id}").content.decode()

    assert 'value="ann@example.com"' in html
    assert f'<option value="{template.id}" selected>' in html
    assert 'value="/admin/leads/lead/compose/?segment=seller"' in html  # back to the list after sending
    assert f"'/admin/leads/lead/{lead.id}/'" in html  # template preview URL works from this page


def test_compose_search_filters_the_list(admin_client: Client, lead: models.Lead) -> None:
    other = models.Lead.objects.create(name="Zebra Data Ltd")

    html = admin_client.get("/admin/leads/lead/compose/?q=zebra").content.decode()

    assert other.name in html
    assert lead.name not in html


def test_first_name_comes_from_primary_contact(lead: models.Lead) -> None:
    template = models.EmailTemplate.objects.create(name="T", subject="For {lead.name}", body="Hi {first name},")
    models.Contact.objects.create(lead=lead, name="Ann Byrne", email="ann@example.com", is_primary=True)

    _, body = render_email_template(template, lead)

    assert body == "Hi Ann,"


def test_first_name_left_as_gap_when_unknown(lead: models.Lead) -> None:
    template = models.EmailTemplate.objects.create(name="T", subject="S", body="Hi {first name},")
    models.Contact.objects.create(lead=lead, name="ann", email="ann@example.com", is_primary=True)

    _, body = render_email_template(template, lead)

    assert body == "Hi {first name},"
