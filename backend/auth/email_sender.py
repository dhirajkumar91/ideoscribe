"""Sending verification codes by email.

Configure SMTP in backend/.env to send real email (Gmail: smtp.gmail.com,
port 587, the Gmail address as SMTP_USER and an App Password as
SMTP_PASSWORD). Without SMTP_HOST, codes are printed to the backend console
instead, which is only suitable for local development.
"""

import os
import smtplib
import ssl
from email.message import EmailMessage
from html import escape


class EmailSendError(Exception):
    """The email could not be sent."""


def _setting(name, default=None):
    value = os.getenv(name)
    return value.strip() if value and value.strip() else default


def smtp_configured():
    """Real email needs a server and, when a user name is set, its password.
    Half-filled settings fall back to the console rather than failing."""
    if not _setting("SMTP_HOST"):
        return False
    return not _setting("SMTP_USER") or bool(_setting("SMTP_PASSWORD"))


def delivery_mode():
    return "email" if smtp_configured() else "console"


_SUBJECTS = {
    "signup": "Confirm your email for Ideoscribe",
    "login": "Your Ideoscribe sign-in code",
    "reset": "Reset your Ideoscribe password",
}
_INTROS = {
    "signup": "Enter this code to finish creating your Ideoscribe account:",
    "login": "Enter this code to sign in to Ideoscribe:",
    "reset": "Enter this code to choose a new password for your Ideoscribe account:",
}


def _build(to_address, code, purpose, minutes):
    sender = _setting("SMTP_FROM") or _setting("SMTP_USER")
    intro = _INTROS.get(purpose, "Your Ideoscribe code:")
    footer = (
        f"The code expires in {minutes} minutes. If you didn't ask for it, you can ignore this email; "
        "nothing changes until the code is used."
    )

    message = EmailMessage()
    message["Subject"] = f"{code} is your code · {_SUBJECTS.get(purpose, 'Ideoscribe')}"
    message["From"] = f"Ideoscribe <{sender}>" if sender and "<" not in sender else sender
    message["To"] = to_address
    message.set_content(f"{intro}\n\n    {code}\n\n{footer}\n\n— Ideoscribe\n")
    message.add_alternative(
        f"""<!doctype html><html><body style="margin:0;background:#f8fafc;font-family:Segoe UI,Arial,sans-serif;color:#0f172a">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="padding:32px 12px"><tr><td align="center">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:480px;background:#ffffff;border:1px solid #e2e8f0;border-radius:16px;padding:32px">
<tr><td style="font-family:Georgia,serif;font-size:22px;font-weight:600;color:#2E2A6B">Ideoscribe</td></tr>
<tr><td style="padding-top:20px;font-size:15px;line-height:22px">{escape(intro)}</td></tr>
<tr><td style="padding:20px 0;font-size:32px;font-weight:700;letter-spacing:8px">{escape(code)}</td></tr>
<tr><td style="font-size:13px;line-height:20px;color:#64748b">{escape(footer)}</td></tr>
</table></td></tr></table></body></html>""",
        subtype="html",
    )
    return message


def send_code(to_address, code, purpose, minutes=10):
    if not smtp_configured():
        # Local development only: no mail server configured.
        print(
            f"[EMAIL CODE] {purpose} code for {to_address}: {code} "
            "(email is not configured: set SMTP_HOST, SMTP_USER and SMTP_PASSWORD in backend/.env)",
            flush=True,
        )
        return

    host = _setting("SMTP_HOST")
    port = int(_setting("SMTP_PORT", "587"))
    user = _setting("SMTP_USER")
    password = _setting("SMTP_PASSWORD")
    if password and "gmail" in host.lower():
        password = password.replace(" ", "")  # Gmail shows App Passwords in groups of four
    message = _build(to_address, code, purpose, minutes)
    context = ssl.create_default_context()
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, context=context, timeout=20) as server:
                if user:
                    server.login(user, password)
                server.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=20) as server:
                server.starttls(context=context)
                if user:
                    server.login(user, password)
                server.send_message(message)
    except (smtplib.SMTPException, OSError) as exc:
        print(f"[EMAIL CODE] Could not send {purpose} code to {to_address}: {type(exc).__name__}: {exc}")
        raise EmailSendError from exc
