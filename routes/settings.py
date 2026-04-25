from __future__ import annotations

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse

from config import OVERRIDABLE_KEYS, set_settings, settings_snapshot

router = APIRouter()


def render(request: Request, name: str, ctx: dict) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(name, {"request": request, **ctx})


@router.get("/settings", response_class=HTMLResponse)
def show(request: Request):
    return render(request, "settings.html", {"values": settings_snapshot(), "saved": False})


@router.post("/settings", response_class=HTMLResponse)
async def save(request: Request):
    form = await request.form()
    values: dict[str, str] = {}
    for key in OVERRIDABLE_KEYS:
        if key == "SMTP_USE_TLS":
            values[key] = "true" if form.get(key) else "false"
        else:
            values[key] = (form.get(key) or "").strip()
    set_settings(values)
    return render(request, "settings.html", {"values": settings_snapshot(), "saved": True})
