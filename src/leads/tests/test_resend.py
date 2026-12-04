import typing as t
from unittest import mock

import pytest
from django.contrib.auth.models import User
from django.test import override_settings

from leads import service
from leads.models import EmailSent, Lead, ResendSender
from leads.resend_mail import ResendError

pytestmark = pytest.mark.django_db


@pytest.fixture
def sender_user() -> User:
    user = User.objects.create_user("wero", "w@example.com", "pw", is_staff=True, first_name="Weronika")
    ResendSender.objects.create(user=user, email="weronika@shannova.ie")
    return user


def _ok(*_a: t.Any, **_k: t.Any) -> mock.Mock:
    res = mock.Mock(status_code=200)
    res.json.return_value = {"id": "re_123"}
    return res


@override_settings(EMAIL_DRY_RUN=False, RESEND_API_KEY="re_test")
def test_send_via_resend_with_bcc_to_self(sender_user: User) -> None:
    lead = Lead.objects.create(name="Kirby Healy")
    with mock.patch("leads.resend_mail.requests.post", side_effect=_ok) as post:
        sent = service.send_email_to_lead(lead, "Hello", "<p>Hi</p>", ["john@kroll.ie"], user=sender_user)
    assert sent.status == EmailSent.Status.SENT
    assert sent.from_email == "Weronika <weronika@shannova.ie>"
    payload = post.call_args.kwargs["json"]
    headers = post.call_args.kwargs["headers"]
    assert payload["to"] == ["john@kroll.ie"] and payload["bcc"] == ["weronika@shannova.ie"]
    assert headers["Authorization"] == "Bearer re_test"
    assert headers["Idempotency-Key"] == f"emailsent-{sent.pk}"


@override_settings(EMAIL_DRY_RUN=False, RESEND_API_KEY="re_test")
def test_resend_refusal_marks_failed(sender_user: User) -> None:
    lead = Lead.objects.create(name="X")
    bad = mock.Mock(status_code=403)
    bad.json.return_value = {"message": "domain not verified"}
    with mock.patch("leads.resend_mail.requests.post", return_value=bad), pytest.raises(ResendError):
        service.send_email_to_lead(lead, "Hello", "<p>Hi</p>", ["a@b.ie"], user=sender_user)
    row = EmailSent.objects.get(lead=lead)
    assert row.status == EmailSent.Status.FAILED and "domain not verified" in row.error_message


def test_no_sender_is_refused() -> None:
    user = User.objects.create_user("nobody", "n@example.com", "pw", is_staff=True)
    lead = Lead.objects.create(name="Y")
    with pytest.raises(ValueError, match="No sending account"):
        service.send_email_to_lead(lead, "Hello", "<p>Hi</p>", ["a@b.ie"], user=user)


@override_settings(EMAIL_DRY_RUN=False, RESEND_API_KEY="")
def test_missing_api_key_is_a_clear_error(sender_user: User) -> None:
    lead = Lead.objects.create(name="Z")
    with pytest.raises(ResendError, match="RESEND_API_KEY"):
        service.send_email_to_lead(lead, "Hello", "<p>Hi</p>", ["a@b.ie"], user=sender_user)
