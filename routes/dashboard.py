from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from db import get_db
from models import Order, Schedule
from routes._helpers import human_when, iso_local
from services import scheduler as sched_svc

router = APIRouter()


def render(request: Request, name: str, ctx: dict) -> HTMLResponse:
    templates = request.app.state.templates
    return templates.TemplateResponse(name, {"request": request, **ctx})


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db)):
    schedules = (
        db.execute(
            select(Schedule).options(selectinload(Schedule.items)).order_by(Schedule.name)
        ).scalars().all()
    )

    upcoming = []
    for sc in schedules:
        if not sc.active:
            continue
        nrt = sched_svc.next_run_time(sc.id)
        if nrt is None:
            continue
        upcoming.append(
            {
                "id": sc.id,
                "name": sc.name,
                "retailer_key": sc.retailer_key,
                "item_count": sum(1 for i in sc.items if i.active),
                "next_run_iso": iso_local(nrt),
                "next_run_human": human_when(nrt),
                "_sort": nrt,
            }
        )
    upcoming.sort(key=lambda u: u["_sort"])
    upcoming = upcoming[:5]

    active_schedules = [
        {
            "id": sc.id,
            "name": sc.name,
            "frequency": sc.frequency,
            "item_count": sum(1 for i in sc.items if i.active),
        }
        for sc in schedules
        if sc.active
    ]

    recent = (
        db.execute(
            select(Order).order_by(Order.triggered_at.desc()).limit(10)
        ).scalars().all()
    )
    sched_by_id = {sc.id: sc for sc in schedules}
    recent_orders = [
        {
            "id": o.id,
            "schedule_name": (sched_by_id.get(o.schedule_id).name if sched_by_id.get(o.schedule_id) else None),
            "triggered_at_human": human_when(o.triggered_at),
            "triggered_by": o.triggered_by,
            "status": o.status,
            "instacart_url": o.instacart_url,
        }
        for o in recent
    ]

    return render(
        request,
        "dashboard.html",
        {
            "upcoming": upcoming,
            "active_schedules": active_schedules,
            "recent_orders": recent_orders,
            "flash": getattr(request.state, "flash", None),
        },
    )
