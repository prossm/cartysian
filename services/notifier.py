"""Notification dispatchers: ntfy, email (SMTP), or none.

Selection is driven by the runtime setting NOTIFICATION_METHOD.
"""
from __future__ import annotations

import asyncio
import logging
import smtplib
from email.message import EmailMessage
from typing import Protocol

import httpx

from config import get_setting, notification_method, smtp_use_tls

log = logging.getLogger(__name__)


class Notifier(Protocol):
    def send(self, subject: str, body: str, url: str | None = None) -> None: ...


class NtfyNotifier:
    def send(self, subject: str, body: str, url: str | None = None) -> None:
        server = (get_setting("NTFY_SERVER", "https://ntfy.sh") or "https://ntfy.sh").rstrip("/")
        topic = get_setting("NTFY_TOPIC", "")
        if not topic or "CHANGEME" in topic:
            log.warning("ntfy topic is not configured; skipping notification")
            return
        url_endpoint = f"{server}/{topic}"
        headers = {
            "Title": subject,
            "Priority": "default",
            "Tags": "shopping_cart",
        }
        if url:
            headers["Click"] = url
            headers["Actions"] = f"view, Open in Instacart, {url}, clear=true"
        try:
            r = httpx.post(url_endpoint, content=body.encode("utf-8"), headers=headers, timeout=10.0)
            r.raise_for_status()
        except Exception:
            log.exception("ntfy notification failed")


class EmailNotifier:
    def send(self, subject: str, body: str, url: str | None = None) -> None:
        host = get_setting("SMTP_HOST")
        port_str = get_setting("SMTP_PORT", "587")
        user = get_setting("SMTP_USER")
        password = get_setting("SMTP_PASS")
        sender = get_setting("SMTP_FROM") or user
        recipient = get_setting("SMTP_TO") or sender
        if not host or not sender or not recipient:
            log.warning("SMTP is not configured; skipping email")
            return
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = sender
        msg["To"] = recipient
        full_body = body if not url else f"{body}\n\n{url}\n"
        msg.set_content(full_body)

        try:
            port = int(port_str or "587")
            if smtp_use_tls():
                with smtplib.SMTP(host, port, timeout=15) as s:
                    s.starttls()
                    if user:
                        s.login(user, password or "")
                    s.send_message(msg)
            else:
                with smtplib.SMTP_SSL(host, port, timeout=15) as s:
                    if user:
                        s.login(user, password or "")
                    s.send_message(msg)
        except Exception:
            log.exception("email notification failed")


class NullNotifier:
    def send(self, subject: str, body: str, url: str | None = None) -> None:
        log.info("notification suppressed (method=none): %s", subject)


def get_notifier() -> Notifier:
    method = notification_method()
    if method == "ntfy":
        return NtfyNotifier()
    if method == "email":
        return EmailNotifier()
    return NullNotifier()


def notify(subject: str, body: str, url: str | None = None) -> None:
    """Best-effort fire-and-forget. Never raises."""
    try:
        get_notifier().send(subject, body, url)
    except Exception:
        log.exception("notifier dispatch failed")
