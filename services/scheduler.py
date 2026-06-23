"""APScheduler wiring + the top-level job that generates a cart and notifies.

`run_schedule` is the single entry point used by both cron-fired jobs and the
"Run now" button. It must remain importable at this exact path because
APScheduler's SQLAlchemyJobStore serializes the function reference by name.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import pytz
from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from config import app_timezone, env_config
from db import session_scope
from models import Order, Schedule
from services import instacart, notifier

log = logging.getLogger(__name__)

_scheduler: Optional[BackgroundScheduler] = None


def get_scheduler() -> BackgroundScheduler:
    global _scheduler
    if _scheduler is None:
        raise RuntimeError("scheduler not initialized; call init_scheduler() first")
    return _scheduler


def init_scheduler() -> BackgroundScheduler:
    global _scheduler
    if _scheduler is not None:
        return _scheduler
    cfg = env_config()
    jobstores = {"default": SQLAlchemyJobStore(url=cfg.database_url)}
    tz = pytz.timezone(app_timezone())
    _scheduler = BackgroundScheduler(jobstores=jobstores, timezone=tz)
    _scheduler.start()
    rebuild_jobs()
    return _scheduler


def shutdown_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def job_id(schedule_id: int) -> str:
    return f"schedule:{schedule_id}"


def trigger_for(schedule: Schedule) -> CronTrigger:
    tz = pytz.timezone(app_timezone())
    if schedule.frequency == "custom_cron":
        if not schedule.cron_expression:
            raise ValueError("custom_cron schedule has no cron_expression")
        return CronTrigger.from_crontab(schedule.cron_expression, timezone=tz)

    hour, minute = _parse_time(schedule.time_of_day)
    if schedule.frequency == "weekly":
        if schedule.day_of_week is None:
            raise ValueError("weekly schedule requires day_of_week")
        return CronTrigger(day_of_week=schedule.day_of_week, hour=hour, minute=minute, timezone=tz)
    if schedule.frequency == "biweekly":
        # APScheduler has no native biweekly. Fire weekly; the job body skips
        # if the previous run was < 13 days ago.
        if schedule.day_of_week is None:
            raise ValueError("biweekly schedule requires day_of_week")
        return CronTrigger(day_of_week=schedule.day_of_week, hour=hour, minute=minute, timezone=tz)
    if schedule.frequency == "monthly":
        if schedule.day_of_month is None:
            raise ValueError("monthly schedule requires day_of_month")
        return CronTrigger(day=schedule.day_of_month, hour=hour, minute=minute, timezone=tz)
    raise ValueError(f"unsupported frequency: {schedule.frequency}")


def _parse_time(value: str | None) -> tuple[int, int]:
    if not value:
        return 9, 0
    try:
        h, m = value.split(":", 1)
        return int(h), int(m)
    except Exception:
        return 9, 0


def upsert_job(schedule: Schedule) -> None:
    sched = get_scheduler()
    if not schedule.active:
        remove_job(schedule.id)
        return
    try:
        trigger = trigger_for(schedule)
    except ValueError as e:
        log.error("Cannot build trigger for schedule %s: %s", schedule.id, e)
        remove_job(schedule.id)
        return
    sched.add_job(
        run_schedule,
        trigger=trigger,
        id=job_id(schedule.id),
        args=[schedule.id],
        replace_existing=True,
        misfire_grace_time=60 * 60,
        coalesce=True,
        max_instances=1,
    )
    log.info("scheduled job %s (%s)", job_id(schedule.id), schedule.frequency)


def remove_job(schedule_id: int) -> None:
    sched = get_scheduler()
    try:
        sched.remove_job(job_id(schedule_id))
    except Exception:
        pass


def next_run_time(schedule_id: int) -> Optional[datetime]:
    sched = get_scheduler()
    job = sched.get_job(job_id(schedule_id))
    if job is None:
        return None
    return job.next_run_time


def rebuild_jobs() -> None:
    """On startup, re-register jobs from the schedules table."""
    sched = get_scheduler()
    with session_scope() as s:
        schedules = s.query(Schedule).all()
        # Detach from session so we can use them after the scope exits.
        for sc in schedules:
            try:
                if sc.active:
                    trigger = trigger_for(sc)
                    sched.add_job(
                        run_schedule,
                        trigger=trigger,
                        id=job_id(sc.id),
                        args=[sc.id],
                        replace_existing=True,
                        misfire_grace_time=60 * 60,
                        coalesce=True,
                        max_instances=1,
                    )
                else:
                    try:
                        sched.remove_job(job_id(sc.id))
                    except Exception:
                        pass
            except Exception:
                log.exception("failed to (re)register job for schedule %s", sc.id)


# ---------------------------------------------------------------------------
# The job itself
# ---------------------------------------------------------------------------

def run_schedule(schedule_id: int, *, triggered_by: str = "schedule") -> Optional[int]:
    """Generate a cart for `schedule_id`. Returns the new Order id (or None)."""
    log.info("run_schedule start schedule_id=%s triggered_by=%s", schedule_id, triggered_by)
    with session_scope() as s:
        schedule = s.get(Schedule, schedule_id)
        if schedule is None:
            log.warning("schedule %s no longer exists", schedule_id)
            return None
        if triggered_by == "schedule" and not schedule.active:
            log.info("schedule %s is inactive; skipping", schedule_id)
            return None

        # Biweekly skip: cron fires weekly, we skip if last run < 13 days ago.
        if (
            triggered_by == "schedule"
            and schedule.frequency == "biweekly"
            and schedule.last_run_at is not None
        ):
            delta = datetime.now(timezone.utc) - schedule.last_run_at
            if delta < timedelta(days=13):
                log.info("biweekly schedule %s skipping (last run %s ago)", schedule_id, delta)
                return None

        items = [it for it in schedule.items if it.active]
        if not items:
            log.warning("schedule %s has no active items; skipping run", schedule_id)
            order = Order(
                schedule_id=schedule.id,
                triggered_by=triggered_by,
                status="failed",
                notes="No active items attached to schedule.",
            )
            s.add(order)
            s.flush()
            order_id = order.id
            notifier.notify(
                subject=f"[Instacart] {schedule.name}: no items",
                body="The schedule has no active items. Nothing to send to Instacart.",
            )
            return order_id

        item_dicts = [
            {
                "name": it.name,
                "quantity": it.quantity,
                "unit": it.unit,
                "preferred_brand": it.preferred_brand,
                "upcs": it.upc_list(),
                "display_text": it.display_text,
            }
            for it in items
        ]
        line_items = instacart.build_line_items(item_dicts)
        title = f"{schedule.name} — {datetime.now().strftime('%Y-%m-%d')}"
        request_payload = instacart.build_request_payload(
            title=title, line_items=line_items, expires_in_days=schedule.expires_in_days
        )

        order = Order(
            schedule_id=schedule.id,
            triggered_by=triggered_by,
            request_payload=json.dumps(request_payload),
            status="generated",
        )
        s.add(order)
        s.flush()

        try:
            result = instacart.create_shopping_list(
                title=title,
                line_items=line_items,
                expires_in_days=schedule.expires_in_days,
                retailer_key=schedule.retailer_key,
            )
        except instacart.InstacartError as e:
            log.exception("Instacart call failed for schedule %s", schedule_id)
            order.status = "failed"
            order.response_payload = json.dumps({"error": str(e), "body": e.body})
            order.notes = str(e)[:500]
            s.flush()
            order_id = order.id
            notifier.notify(
                subject=f"[Instacart] {schedule.name} FAILED",
                body=f"Could not generate cart: {e}",
            )
            return order_id

        order.instacart_url = result.url
        order.response_payload = json.dumps(result.raw)
        schedule.last_run_at = datetime.now(timezone.utc)
        s.flush()
        order_id = order.id
        # Capture before the session closes: committing expires ORM attributes,
        # and `schedule` is detached once we leave the scope.
        schedule_name = schedule.name
        item_count = len(items)

    notifier.notify(
        subject=f"[Instacart] {schedule_name} ready ({item_count} items)",
        body=(
            f"Your '{schedule_name}' cart is ready. Tap to open in Instacart, "
            f"pick a delivery window, and check out."
        ),
        url=result.url,
    )
    log.info("run_schedule done order_id=%s", order_id)
    return order_id
