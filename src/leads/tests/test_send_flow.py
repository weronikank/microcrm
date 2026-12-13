"""Tests for the quicker send flow: saved addresses, suggested templates, saving new addresses."""

import pytest
from django.test import Client

from leads import models
from leads.admin import _lead_email_options, _save_new_recipients, _suggest_template

pytestmark = pytest.mark.django_db


@pytest.fixture
def seller_templates() -> tuple[models.EmailTemplate, models.EmailTemplate]:
    first = models.EmailTemplate.objects.create(name="Data seller 1 - First", subject="Hi", body="Hello")
    follow = models.EmailTemplate.objects.create(name="Data seller 2 - Follow-up", subject="Re: Hi", body="Again")
    return first, follow


def test_email_options_list_primary_first_without_duplicates(lead: models.Lead) -> None:
    lead.email = "Main@example.com"
    lead.save()
    models.Contact.objects.create(lead=lead, name="Ann", role="Partner", email="ann@example.com")
    models.Contact.objects.create(lead=lead, name="Bob", email="main@example.com", is_primary=True)

    options = _lead_email_options(lead)

    assert [o["email"] for o in options] == ["main@example.com", "ann@example.com"]
    assert options[0]["primary"] is True
    assert options[1]["label"] == "Ann, Partner"


def test_suggest_template_follows_segment_and_history(
    lead: models.Lead, seller_templates: tuple[models.EmailTemplate, models.EmailTemplate]
) -> None:
    first, follow = seller_templates
    lead.segment = models.Lead.Segment.SELLER
    lead.save()
    assert _suggest_template(lead) == first

    models.EmailSent.objects.create(
        lead=lead, subject="Hi", body="Hello", to=["x@example.com"], status=models.EmailSent.Status.SENT
    )
    assert _suggest_template(lead) == follow

    models.EmailSent.objects.create(
        lead=lead, subject="Re", body="Again", to=["x@example.com"], status=models.EmailSent.Status.SENT
    )
    assert _suggest_template(lead) == follow  # the sequence has run out, so the last step stays suggested


def test_suggest_template_needs_a_segment(
    lead: models.Lead, seller_templates: tuple[models.EmailTemplate, models.EmailTemplate]
) -> None:
    lead.segment = ""
    lead.save()
    assert _suggest_template(lead) is None


def test_save_new_recipients_creates_primary_contact_once(lead: models.Lead) -> None:
    created = _save_new_recipients(lead, ["new@example.com", "NEW@example.com", "not-an-email"])

    assert created == 1
    contact = lead.contacts.get()
    assert contact.email == "new@example.com"
    assert contact.is_primary is True
    assert _save_new_recipients(lead, ["new@example.com"]) == 0


def test_send_form_prefills_address_and_template(
    admin_client: Client,
    lead: models.Lead,
    seller_templates: tuple[models.EmailTemplate, models.EmailTemplate],
) -> None:
    lead.segment = models.Lead.Segment.SELLER
    lead.save()
    models.Contact.objects.create(lead=lead, name="Ann", email="ann@example.com", is_primary=True)

    html = admin_client.get(f"/admin/leads/lead/{lead.id}/send-email/").content.decode()

    assert 'value="ann@example.com"' in html
    assert 'data-email="ann@example.com"' in html
    assert f'<option value="{seller_templates[0].id}" selected>' in html


def test_leads_list_has_send_email_row_action(admin_client: Client, lead: models.Lead) -> None:
    response = admin_client.get(f"/admin/leads/lead/{lead.id}/send-email-row/")
    assert response.status_code == 302
    assert response["Location"] == f"/admin/leads/lead/{lead.id}/send-email/"
