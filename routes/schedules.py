from __future__ import annotations

import json
import logging
from types import SimpleNamespace
from typing import Iterable

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from config import get_setting
from db import get_db, session_scope
from models import Item, RetailerCache, Schedule
from routes._helpers import frequency_label, human_when, iso_local
from services import instacart as instacart_svc
from services import scheduler as sched_svc

log = logging.getLogger(__name__)

router = APIRouter()


def render(request: Request, name: str, ctx: dict) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(name, {"request": request, **ctx})


@router.get("/schedules", response_class=HTMLResponse)
def list_schedules(request: Request, db: Session = Depends(get_db)):
    schedules = (
        db.execute(
            select(Schedule).options(selectinload(Schedule.items)).order_by(Schedule.name)
        ).scalars().all()
    )
    rows = []
    for sc in schedules:
        nrt = sched_svc.next_run_time(sc.id) if sc.active else None
        rows.append(
            SimpleNamespace(
                id=sc.id,
                name=sc.name,
                frequency_label=frequency_label(sc),
                retailer_key=sc.retailer_key,
                item_count=sum(1 for i in sc.items if i.active),
                next_run_human=human_when(nrt),
                next_run_iso=iso_local(nrt),
                active=sc.active,
            )
        )
    return render(request, "schedules/list.html", {"schedules": rows})


def _form_context(request: Request, schedule_obj, all_items, selected_ids: Iterable[int], errors: list[str]) -> HTMLResponse:
    return render(
        request,
        "schedules/form.html",
        {
            "schedule": schedule_obj,
            "all_items": all_items,
            "selected_item_ids": set(selected_ids),
            "default_postal_code": get_setting("DEFAULT_POSTAL_CODE", "12508"),
            "default_retailer_key": get_setting("DEFAULT_RETAILER_KEY", "stop_and_shop"),
            "errors": errors,
        },
    )


@router.get("/schedules/new", response_class=HTMLResponse)
def new_schedule(request: Request, db: Session = Depends(get_db)):
    all_items = db.execute(select(Item).order_by(Item.name)).scalars().all()
    blank = SimpleNamespace(
        id=None,
        name="",
        frequency="weekly",
        day_of_week=5,  # Sat
        day_of_month=1,
        time_of_day="09:00",
        cron_expression="",
        retailer_key="",
        postal_code="",
        expires_in_days=7,
        active=True,
    )
    return _form_context(request, blank, all_items, [], [])


@router.get("/schedules/{schedule_id}/edit", response_class=HTMLResponse)
def edit_schedule(schedule_id: int, request: Request, db: Session = Depends(get_db)):
    sc = db.get(Schedule, schedule_id)
    if sc is None:
        return RedirectResponse("/schedules", status_code=303)
    all_items = db.execute(select(Item).order_by(Item.name)).scalars().all()
    selected = [i.id for i in sc.items]
    return _form_context(request, sc, all_items, selected, [])


def _validate_form(
    name: str,
    frequency: str,
    day_of_week: str,
    day_of_month: str,
    time_of_day: str,
    cron_expression: str,
    retailer_key: str,
    postal_code: str,
    expires_in_days: str,
) -> tuple[list[str], dict]:
    errors: list[str] = []
    if not name.strip():
        errors.append("Name is required.")
    if frequency not in ("weekly", "biweekly", "monthly", "custom_cron"):
        errors.append("Invalid frequency.")
    if not retailer_key.strip():
        errors.append("Retailer key is required.")
    if not postal_code.strip():
        errors.append("Postal code is required.")
    try:
        expires = int(expires_in_days or "7")
        if expires < 1 or expires > 365:
            errors.append("Expires in (days) must be 1-365.")
    except ValueError:
        errors.append("Expires in (days) must be a number.")
        expires = 7

    dow = None
    dom = None
    cron = None
    tod = None
    if frequency in ("weekly", "biweekly"):
        try:
            dow = int(day_of_week)
            if not 0 <= dow <= 6:
                errors.append("Day of week must be 0-6.")
        except ValueError:
            errors.append("Day of week is required for weekly/biweekly.")
    if frequency == "monthly":
        try:
            dom = int(day_of_month)
            if not 1 <= dom <= 28:
                errors.append("Day of month must be 1-28.")
        except ValueError:
            errors.append("Day of month is required for monthly.")
    if frequency in ("weekly", "biweekly", "monthly"):
        tod = (time_of_day or "09:00").strip()
        try:
            h, m = tod.split(":")
            if not (0 <= int(h) <= 23 and 0 <= int(m) <= 59):
                errors.append("Time of day must be HH:MM 24h.")
        except Exception:
            errors.append("Time of day must be HH:MM 24h.")
    if frequency == "custom_cron":
        cron = cron_expression.strip()
        if not cron:
            errors.append("Cron expression is required.")

    cleaned = {
        "name": name.strip(),
        "frequency": frequency,
        "day_of_week": dow,
        "day_of_month": dom,
        "time_of_day": tod,
        "cron_expression": cron,
        "retailer_key": retailer_key.strip(),
        "postal_code": postal_code.strip(),
        "expires_in_days": expires,
    }
    return errors, cleaned


@router.post("/schedules", response_class=HTMLResponse)
def create_schedule(
    request: Request,
    db: Session = Depends(get_db),
    name: str = Form(""),
    frequency: str = Form("weekly"),
    day_of_week: str = Form("5"),
    day_of_month: str = Form("1"),
    time_of_day: str = Form("09:00"),
    cron_expression: str = Form(""),
    retailer_key: str = Form(""),
    postal_code: str = Form(""),
    expires_in_days: str = Form("7"),
    active: str = Form(None),
    item_ids: list[int] = Form([]),
):
    errors, cleaned = _validate_form(
        name, frequency, day_of_week, day_of_month, time_of_day,
        cron_expression, retailer_key, postal_code, expires_in_days,
    )
    if errors:
        all_items = db.execute(select(Item).order_by(Item.name)).scalars().all()
        draft = SimpleNamespace(id=None, active=bool(active), **cleaned)
        return _form_context(request, draft, all_items, item_ids, errors)

    sc = Schedule(active=bool(active), **cleaned)
    if item_ids:
        sc.items = list(db.execute(select(Item).where(Item.id.in_(item_ids))).scalars().all())
    db.add(sc)
    db.commit()
    db.refresh(sc)
    try:
        sched_svc.upsert_job(sc)
    except Exception:
        log.exception("scheduler upsert failed")
    return RedirectResponse("/schedules", status_code=303)


@router.post("/schedules/{schedule_id}", response_class=HTMLResponse)
def update_schedule(
    schedule_id: int,
    request: Request,
    db: Session = Depends(get_db),
    name: str = Form(""),
    frequency: str = Form("weekly"),
    day_of_week: str = Form("5"),
    day_of_month: str = Form("1"),
    time_of_day: str = Form("09:00"),
    cron_expression: str = Form(""),
    retailer_key: str = Form(""),
    postal_code: str = Form(""),
    expires_in_days: str = Form("7"),
    active: str = Form(None),
    item_ids: list[int] = Form([]),
):
    sc = db.get(Schedule, schedule_id)
    if sc is None:
        return RedirectResponse("/schedules", status_code=303)
    errors, cleaned = _validate_form(
        name, frequency, day_of_week, day_of_month, time_of_day,
        cron_expression, retailer_key, postal_code, expires_in_days,
    )
    if errors:
        all_items = db.execute(select(Item).order_by(Item.name)).scalars().all()
        draft = SimpleNamespace(id=sc.id, active=bool(active), **cleaned)
        return _form_context(request, draft, all_items, item_ids, errors)

    for k, v in cleaned.items():
        setattr(sc, k, v)
    sc.active = bool(active)
    sc.items = list(db.execute(select(Item).where(Item.id.in_(item_ids))).scalars().all()) if item_ids else []
    db.commit()
    db.refresh(sc)
    try:
        sched_svc.upsert_job(sc)
    except Exception:
        log.exception("scheduler upsert failed")
    return RedirectResponse("/schedules", status_code=303)


@router.post("/schedules/{schedule_id}/delete")
def delete_schedule(schedule_id: int, db: Session = Depends(get_db)):
    sc = db.get(Schedule, schedule_id)
    if sc is not None:
        db.delete(sc)
        db.commit()
    sched_svc.remove_job(schedule_id)
    return RedirectResponse("/schedules", status_code=303)


@router.post("/schedules/{schedule_id}/run")
def run_now(schedule_id: int):
    """Trigger a manual run synchronously and return a small status fragment."""
    try:
        order_id = sched_svc.run_schedule(schedule_id, triggered_by="manual")
    except Exception as e:
        log.exception("manual run failed")
        return HTMLResponse(
            f"<div class='text-xs text-rose-700'>Run failed: {e}</div>",
            status_code=500,
        )
    if order_id is None:
        return HTMLResponse("<div class='text-xs text-slate-500'>Skipped (no eligible items).</div>")
    return HTMLResponse(
        f"<div class='text-xs text-emerald-700'>Generated order #{order_id}. <a href='/orders' class='underline'>View</a></div>"
    )


@router.get("/api/retailers")
def api_retailers(postal_code: str = ""):
    postal_code = (postal_code or "").strip()
    if not postal_code:
        return HTMLResponse("<span class='text-rose-700'>Enter a postal code.</span>")

    # Cache lookup
    with session_scope() as s:
        cached = s.get(RetailerCache, postal_code)
        if cached is not None:
            try:
                retailers = json.loads(cached.payload)
            except Exception:
                retailers = None
        else:
            retailers = None

    if retailers is None:
        try:
            retailers = instacart_svc.lookup_retailers(postal_code)
        except instacart_svc.InstacartError as e:
            return HTMLResponse(f"<span class='text-rose-700'>Lookup failed: {e}</span>")
        with session_scope() as s:
            row = s.get(RetailerCache, postal_code)
            payload = json.dumps(retailers)
            if row is None:
                s.add(RetailerCache(postal_code=postal_code, payload=payload))
            else:
                row.payload = payload

    if not retailers:
        return HTMLResponse("<span class='text-slate-500'>No retailers found for that ZIP.</span>")

    rows = []
    for r in retailers[:30]:
        key = r.get("retailer_key") or r.get("key") or r.get("id") or ""
        name = r.get("name") or r.get("retailer_name") or key
        rows.append(
            f"<button type='button' class='block text-left text-xs text-emerald-700 hover:underline' "
            f"onclick=\"document.getElementById('retailer_key').value='{key}'\">{name} <span class='text-slate-400'>· {key}</span></button>"
        )
    return HTMLResponse("<div class='space-y-1 max-h-48 overflow-y-auto'>" + "".join(rows) + "</div>")
