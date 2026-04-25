from __future__ import annotations

from types import SimpleNamespace

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from db import get_db
from models import Item

router = APIRouter(prefix="/items")


def render(request: Request, name: str, ctx: dict) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(name, {"request": request, **ctx})


@router.get("", response_class=HTMLResponse)
def list_items(request: Request, db: Session = Depends(get_db)):
    items = (
        db.execute(select(Item).options(selectinload(Item.schedules)).order_by(Item.name)).scalars().all()
    )
    rows = [
        SimpleNamespace(
            id=it.id,
            name=it.name,
            quantity=it.quantity,
            unit=it.unit,
            preferred_brand=it.preferred_brand,
            display_text=it.display_text,
            active=it.active,
            schedule_count=len(it.schedules),
        )
        for it in items
    ]
    return render(request, "items/list.html", {"items": rows})


@router.get("/new", response_class=HTMLResponse)
def new_item(request: Request):
    blank = SimpleNamespace(id=None, name="", quantity=1, unit="", preferred_brand="", upcs="", display_text="", notes="", active=True)
    return render(request, "items/form.html", {"item": blank, "errors": []})


@router.get("/{item_id}/edit", response_class=HTMLResponse)
def edit_item(item_id: int, request: Request, db: Session = Depends(get_db)):
    item = db.get(Item, item_id)
    if item is None:
        return RedirectResponse("/items", status_code=303)
    return render(request, "items/form.html", {"item": item, "errors": []})


def _validate(name: str, quantity_str: str) -> tuple[list[str], float]:
    errors: list[str] = []
    if not name.strip():
        errors.append("Name is required.")
    quantity = 1.0
    try:
        quantity = float(quantity_str)
        if quantity <= 0:
            errors.append("Quantity must be greater than 0.")
    except ValueError:
        errors.append("Quantity must be a number.")
    return errors, quantity


@router.post("", response_class=HTMLResponse)
def create_item(
    request: Request,
    db: Session = Depends(get_db),
    name: str = Form(""),
    quantity: str = Form("1"),
    unit: str = Form(""),
    preferred_brand: str = Form(""),
    upcs: str = Form(""),
    display_text: str = Form(""),
    notes: str = Form(""),
    active: str = Form(None),
):
    errors, qty = _validate(name, quantity)
    if errors:
        draft = SimpleNamespace(id=None, name=name, quantity=quantity, unit=unit, preferred_brand=preferred_brand, upcs=upcs, display_text=display_text, notes=notes, active=bool(active))
        return render(request, "items/form.html", {"item": draft, "errors": errors})

    item = Item(
        name=name.strip(),
        quantity=qty,
        unit=unit.strip() or None,
        preferred_brand=preferred_brand.strip() or None,
        upcs=upcs.strip() or None,
        display_text=display_text.strip() or None,
        notes=notes.strip() or None,
        active=bool(active),
    )
    db.add(item)
    db.commit()
    return RedirectResponse("/items", status_code=303)


@router.post("/{item_id}", response_class=HTMLResponse)
def update_item(
    item_id: int,
    request: Request,
    db: Session = Depends(get_db),
    name: str = Form(""),
    quantity: str = Form("1"),
    unit: str = Form(""),
    preferred_brand: str = Form(""),
    upcs: str = Form(""),
    display_text: str = Form(""),
    notes: str = Form(""),
    active: str = Form(None),
):
    item = db.get(Item, item_id)
    if item is None:
        return RedirectResponse("/items", status_code=303)
    errors, qty = _validate(name, quantity)
    if errors:
        draft = SimpleNamespace(id=item.id, name=name, quantity=quantity, unit=unit, preferred_brand=preferred_brand, upcs=upcs, display_text=display_text, notes=notes, active=bool(active))
        return render(request, "items/form.html", {"item": draft, "errors": errors})

    item.name = name.strip()
    item.quantity = qty
    item.unit = unit.strip() or None
    item.preferred_brand = preferred_brand.strip() or None
    item.upcs = upcs.strip() or None
    item.display_text = display_text.strip() or None
    item.notes = notes.strip() or None
    item.active = bool(active)
    db.commit()
    return RedirectResponse("/items", status_code=303)


@router.post("/{item_id}/delete")
def delete_item(item_id: int, db: Session = Depends(get_db)):
    item = db.get(Item, item_id)
    if item is not None:
        db.delete(item)
        db.commit()
    return RedirectResponse("/items", status_code=303)
