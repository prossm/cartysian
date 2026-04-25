# Instacart Staples

A small self-hosted web app that maintains a library of recurring grocery
**staples**, schedules them, and on a cron generates a pre-loaded
[Instacart shoppable cart URL](https://docs.instacart.com/developer_platform_api/)
and pings your phone. Tap the link → Instacart opens with everything in your
cart → pick a window → check out.

This app does **not** place orders for you — Instacart's API doesn't allow
that. The trigger is "build the cart and notify me", not "buy the groceries".

## What's in the box

- **Items** — your staples library (name, qty, unit, brand, UPCs, notes).
- **Schedules** — cron rules (weekly/biweekly/monthly/custom) with a retailer
  key, postal code, and a list of items.
- **Orders** — log of every generated cart URL with status & full payload.
- **Notifications** — `ntfy` (default) or SMTP email or none.
- **Dashboard** — upcoming runs, active schedules, recent orders, "Run now".

## Stack

Python 3.11+ · FastAPI · SQLite · SQLAlchemy 2 · Alembic · APScheduler ·
Jinja2 + HTMX · Tailwind (CDN) · httpx.

No build step. One process. One SQLite file under `data/`.

## Quick start

```bash
git clone <this repo> instacart-staples
cd instacart-staples
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # then edit .env: at minimum INSTACART_API_KEY
python -m uvicorn main:app --host 0.0.0.0 --port 8080
```

Open http://localhost:8080 → add an item → add a schedule → click **Run now**.

For full setup (getting an Instacart API key, picking a retailer key,
deploying to a Raspberry Pi, configuring ntfy, etc.) see
[USER_SETUP.md](./USER_SETUP.md).

## Layout

```
main.py             FastAPI app, lifespan (migrations, scheduler), basic-auth middleware
config.py           env loading + DB-backed settings overlay
db.py               SQLAlchemy engine/session
models.py           ORM models
alembic/            migrations (auto-applied at startup)
services/
  instacart.py      Instacart API client (products_link, retailers)
  scheduler.py      APScheduler wiring + the run_schedule job
  notifier.py       ntfy / email / none
routes/             FastAPI routers
templates/          Jinja2 + HTMX
tools/
  lookup_retailers.py   `python -m tools.lookup_retailers 12508`
deploy/
  instacart-staples.service   systemd unit
data/               SQLite file (gitignored)
```
