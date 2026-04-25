"""Tiny presentation helpers shared across routes."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

import pytz

from config import app_timezone


def to_local(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(pytz.timezone(app_timezone()))


def human_when(dt: Optional[datetime]) -> str:
    """Like 'in 3 days, Sat at 9:00 AM' or '2 hours ago'."""
    local = to_local(dt)
    if local is None:
        return "—"
    now = datetime.now(pytz.timezone(app_timezone()))
    delta = local - now
    secs = int(delta.total_seconds())
    future = secs >= 0
    s = abs(secs)
    if s < 60:
        return "just now" if future else "moments ago"
    minutes = s // 60
    hours = minutes // 60
    days = hours // 24
    if days >= 1:
        when = local.strftime("%a at %-I:%M %p")
        return f"in {days} day{'s' if days != 1 else ''}, {when}" if future else f"{days} day{'s' if days != 1 else ''} ago"
    if hours >= 1:
        return f"in {hours} hour{'s' if hours != 1 else ''}" if future else f"{hours} hour{'s' if hours != 1 else ''} ago"
    return f"in {minutes} min" if future else f"{minutes} min ago"


def iso_local(dt: Optional[datetime]) -> str:
    local = to_local(dt)
    if local is None:
        return ""
    return local.strftime("%Y-%m-%d %H:%M %Z")


def frequency_label(sc) -> str:
    days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    if sc.frequency == "weekly":
        d = days[sc.day_of_week] if sc.day_of_week is not None else "?"
        return f"weekly · {d} {sc.time_of_day or '09:00'}"
    if sc.frequency == "biweekly":
        d = days[sc.day_of_week] if sc.day_of_week is not None else "?"
        return f"biweekly · {d} {sc.time_of_day or '09:00'}"
    if sc.frequency == "monthly":
        return f"monthly · day {sc.day_of_month or 1} {sc.time_of_day or '09:00'}"
    if sc.frequency == "custom_cron":
        return f"cron · {sc.cron_expression}"
    return sc.frequency
