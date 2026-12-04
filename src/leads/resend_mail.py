"""Send email through the Resend HTTPS API (works where outbound SMTP is blocked, e.g. Render's free plan)."""

import logging
import typing as t

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

RESEND_URL = "https://api.resend.com/emails"


class ResendError(Exception):
    """Resend refused the message or could not be reached."""


def send_email_via_resend(  # noqa: PLR0913
    from_email: str,
    to: list[str],
    subject: str,
    body: str,
    bcc: list[str] | None = None,
    idempotency_key: str | None = None,
) -> str:
    """Send one HTML email; returns Resend's message id.

    ``idempotency_key`` makes a retried request for the same EmailSent row a no-op on Resend's side.
    Respects EMAIL_DRY_RUN (logs instead of sending).
    """
    if settings.EMAIL_DRY_RUN:
        logger.info("[DRY RUN] Resend send from %s to %s: %s", from_email, to, subject)
        return "dry-run"
    key = settings.RESEND_API_KEY
    if not key:
        raise ResendError("RESEND_API_KEY is not set on the server")
    payload: dict[str, t.Any] = {"from": from_email, "to": to, "subject": subject, "html": body}
    if bcc:
        payload["bcc"] = bcc
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    try:
        response = requests.post(RESEND_URL, json=payload, headers=headers, timeout=20)
    except requests.RequestException as exc:
        raise ResendError(f"could not reach Resend: {exc}") from exc
    if response.status_code >= 300:  # noqa: PLR2004
        try:
            detail = response.json().get("message") or response.text
        except ValueError:
            detail = response.text
        raise ResendError(f"Resend refused the email ({response.status_code}): {detail}")
    return str(response.json().get("id", ""))
