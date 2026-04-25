from __future__ import annotations

import json
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from db import get_db
from models import Order, Schedule
from routes._helpers import human_when

router = APIRouter(prefix="/orders")


def render(request: Request, name: str, ctx: dict) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(name, {"request": request, **ctx})


@router.get("", response_class=HTMLResponse)
def list_orders(request: Request, db: Session = Depends(get_db)):
    orders = db.execute(select(Order).order_by(Order.triggered_at.desc()).limit(200)).scalars().all()
    sched_ids = {o.schedule_id for o in orders if o.schedule_id}
    schedules = (
        db.execute(select(Schedule).where(Schedule.id.in_(sched_ids))).scalars().all() if sched_ids else []
    )
    name_by_id = {sc.id: sc.name for sc in schedules}
    rows = [
        SimpleNamespace(
            id=o.id,
            schedule_name=name_by_id.get(o.schedule_id),
            triggered_at_human=human_when(o.triggered_at),
            triggered_by=o.triggered_by,
            status=o.status,
            instacart_url=o.instacart_url,
            notes=o.notes,
        )
        for o in orders
    ]
    return render(request, "orders/list.html", {"orders": rows})


@router.post("/{order_id}/status")
def update_status(order_id: int, status: str = Form(...), db: Session = Depends(get_db)):
    if status not in ("generated", "opened", "completed", "failed"):
        return Response(status_code=400)
    order = db.get(Order, order_id)
    if order is not None:
        order.status = status
        db.commit()
    return Response(status_code=204)


@router.get("/{order_id}/payload", response_class=HTMLResponse)
def view_payload(order_id: int, request: Request, db: Session = Depends(get_db)):
    order = db.get(Order, order_id)
    if order is None:
        return RedirectResponse("/orders", status_code=303)
    return render(
        request,
        "orders/payload.html",
        {
            "order": order,
            "request_pretty": _pretty(order.request_payload),
            "response_pretty": _pretty(order.response_payload),
        },
    )


def _pretty(raw: str | None) -> str:
    if not raw:
        return "(none)"
    try:
        return json.dumps(json.loads(raw), indent=2)
    except Exception:
        return raw
