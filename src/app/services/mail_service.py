"""Outgoing email over SMTP (Gmail by default: SMTP_USER + a Google App Password)."""
import html
import logging
import smtplib
from email.message import EmailMessage

from ..core import config

logger = logging.getLogger(__name__)


def send_verification_email(to: str, name: str, link: str) -> None:
    if not (config.SMTP_USER and config.SMTP_PASSWORD):
        # Dev fallback so sign-up can be tested without mail credentials
        logger.warning("SMTP is not configured; verification link for %s: %s", to, link)
        return

    msg = EmailMessage()
    msg["Subject"] = "Verify your Zabaan-e-Kissan account"
    msg["From"] = config.MAIL_FROM or config.SMTP_USER
    msg["To"] = to
    msg.set_content(
        f"Assalam-o-Alaikum {name},\n\n"
        f"Open this link to verify your Zabaan-e-Kissan account:\n{link}\n\n"
        f"The link works for {config.VERIFY_EXPIRE_HOURS} hours. If you did not sign up, ignore this email."
    )
    safe_name, safe_link = html.escape(name), html.escape(link, quote=True)
    msg.add_alternative(f"""\
<div style="font-family:Arial,sans-serif;max-width:480px;margin:auto;padding:24px;color:#1b2a20">
  <h2 style="color:#1F6F43;margin:0 0 12px">Zabaan-e-Kissan</h2>
  <p>Assalam-o-Alaikum {safe_name},</p>
  <p>Tap the button to verify your account.</p>
  <p style="margin:24px 0"><a href="{safe_link}" style="background:#1F6F43;color:#fff;padding:12px 22px;
     border-radius:10px;text-decoration:none;font-weight:bold">Verify my account</a></p>
  <p style="font-size:13px;color:#5b6b60">The link works for {config.VERIFY_EXPIRE_HOURS} hours.
     If you did not sign up, ignore this email.</p>
</div>""", subtype="html")

    try:
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=20) as smtp:
            smtp.starttls()
            smtp.login(config.SMTP_USER, config.SMTP_PASSWORD)
            smtp.send_message(msg)
        logger.info("Verification email sent to %s", to)
    except Exception:
        logger.exception("Could not send verification email to %s", to)
