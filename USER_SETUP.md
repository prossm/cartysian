# Instacart Staples — User Setup

This is the end-to-end setup for someone (you) installing this app fresh.
It assumes you're comfortable with the terminal and Python but have not used
the Instacart Developer Platform API before.

The order matters: get the app running locally with a development API key
first, prove the flow works, then deploy to your Pi, and only then switch to
a production API key.

---

## 1. Get an Instacart Developer Platform API key

1. Go to the Instacart Developer Platform docs:
   <https://docs.instacart.com/developer_platform_api/>
2. Follow the "Get started" link to the developer portal and sign in (or
   create an account). The portal handles both **development** and
   **production** keys.
3. If access is gated (Instacart sometimes requires you to request access),
   submit the form. Approval has been near-instant in some cases and several
   business days in others. While you wait, the rest of this setup still
   works — you just won't be able to generate real cart URLs yet.
4. Once you have access, **create a development key first**. Development keys
   point at `https://connect.dev.instacart.tools/` and return URLs that open
   the Instacart UI in a sandbox-like mode, perfect for testing without
   risking real grocery orders.
5. Copy the key (it looks like `keys.xxxxxxxxxxxxxxxx`) into `.env`:
   ```env
   INSTACART_API_KEY=keys.xxxxxxxxxxxxxxxx
   INSTACART_ENV=dev
   ```
6. Hold off creating the production key until step 6 below.

> **Never commit your `.env`.** It is already in `.gitignore`.

---

## 2. Find your preferred retailer key

Each Instacart cart is opened against a specific retailer (Stop & Shop,
Wegmans, etc.). The API identifies them by a `retailer_key` string. You need
to know which `retailer_key` corresponds to the store you actually order from.

There are two ways to look this up.

### Option A — Built-in CLI helper

After you've set `INSTACART_API_KEY` in `.env` and installed dependencies
(step 3 below):

```bash
.venv/bin/python -m tools.lookup_retailers 12508
```

(Replace `12508` with your postal code.) You'll see something like:

```
NAME                                      RETAILER_KEY
--------------------------------------------------------------------------------
Stop & Shop                               stop_and_shop
Wegmans                                   wegmans
ShopRite                                  shoprite
Hannaford                                 hannaford
ALDI                                      aldi
...
```

Copy the `retailer_key` for the store you want.

### Option B — Built-in admin button (after the app is running)

Open `/schedules/new` in the web UI, type your postal code, and click
**Lookup**. The result list is clickable and auto-fills the field for you.

### Option C — Raw curl

```bash
curl -s -H "Authorization: Bearer $INSTACART_API_KEY" \
  "https://connect.dev.instacart.tools/idp/v1/retailers?postal_code=12508&country_code=US" \
  | python -m json.tool | head -40
```

---

## 3. Local first run (development env)

Requires Python **3.11 or newer**.

```bash
git clone <repo> instacart-staples
cd instacart-staples

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# edit .env — at minimum:
#   INSTACART_API_KEY=keys.xxxxxx
#   INSTACART_ENV=dev
#   DEFAULT_POSTAL_CODE=12508
#   DEFAULT_RETAILER_KEY=stop_and_shop   (use whatever you found in step 2)
#   NTFY_TOPIC=instacart-staples-<some-long-random-string>

# Migrations run automatically at startup, but you can also run them manually:
# alembic upgrade head

python -m uvicorn main:app --host 0.0.0.0 --port 8080
```

Then in a browser: <http://localhost:8080>.

**Smoke test:**

1. Click **Items → + New item**, add e.g. "Oat Milk", quantity 2, unit
   `carton`, brand `Oatly`. Save.
2. Click **Schedules → + New schedule**, give it a name, frequency *weekly*,
   pick a day & time, your `retailer_key`, and tick the item you just added.
   Save.
3. Click **Run now** on the new schedule. You should see "Generated order #1"
   and **Orders** should show one row with status `generated` and an
   Instacart URL.
4. Open the URL in a new tab. Instacart should load with your line items
   pre-populated.
5. (Optional) Set a schedule with frequency *custom_cron* and an expression
   like `*/2 * * * *` (every 2 minutes), wait, and confirm a new order
   appears on its own — proves the scheduler is firing.

---

## 4. Set up notifications

### Recommended: ntfy

ntfy is a free, no-account, self-hostable push-notification service.

1. Install the ntfy app: [iOS](https://apps.apple.com/us/app/ntfy/id1625396347)
   or [Android](https://play.google.com/store/apps/details?id=io.heckel.ntfy).
2. In `.env`, pick a long, hard-to-guess topic name (anyone who knows it can
   read your notifications):
   ```env
   NOTIFICATION_METHOD=ntfy
   NTFY_SERVER=https://ntfy.sh
   NTFY_TOPIC=instacart-staples-9f3kq2vh1z-private
   ```
3. In the ntfy app, tap **+** and subscribe to the same topic against the
   same server.
4. Restart the app, click **Run now** on a schedule, and confirm a push
   notification arrives with a tappable "Open in Instacart" action.

If you want stronger isolation, run your own ntfy server on the Pi (or
another box) and point `NTFY_SERVER` at it.

### Alternative: Email (SMTP)

In `.env`:

```env
NOTIFICATION_METHOD=email
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USER=you@example.com
SMTP_PASS=app-specific-password
SMTP_FROM=you@example.com
SMTP_TO=you@example.com
SMTP_USE_TLS=true     # false → SMTPS on connect
```

The Settings page can override these without restarting, except for changes
that affect the scheduler (timezone) which want a restart.

### None

Set `NOTIFICATION_METHOD=none` and the app just logs each generated URL to
stdout. Useful while testing.

---

## 5. Deploy to a Raspberry Pi

Tested target: **Raspberry Pi OS 64-bit (Bookworm)**. Anything Linux-y with
Python 3.11+ will work; Bookworm ships 3.11 by default. If you're on an
older release (e.g. Bullseye, which ships 3.9), upgrade or use `pyenv`:

```bash
# Bullseye-only: install a newer Python via apt or pyenv
sudo apt update
sudo apt install -y build-essential libssl-dev libffi-dev python3-venv git
# (For 3.11 specifically, follow https://www.piwheels.org/ or use pyenv.)
```

### Install

```bash
sudo apt update
sudo apt install -y python3-venv git
cd /home/pi
git clone <repo> instacart-staples
cd instacart-staples
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
cp .env.example .env
nano .env   # fill in API key, retailer, ntfy topic, etc.
mkdir -p data
chmod 700 data
```

### Run as a systemd service

A unit file is included at `deploy/instacart-staples.service`. It assumes
the repo is at `/home/pi/instacart-staples` and runs as user `pi`. Edit it
if your paths differ.

```bash
sudo cp deploy/instacart-staples.service /etc/systemd/system/instacart-staples.service
sudo systemctl daemon-reload
sudo systemctl enable --now instacart-staples
sudo systemctl status instacart-staples
```

Tail the logs:

```bash
journalctl -u instacart-staples -f
```

The web UI is now reachable at `http://<your-pi-ip>:8080`.

> **Add basic auth before exposing it.** The Pi binds to `0.0.0.0`, so
> anyone on your LAN can hit the UI. Set `BASIC_AUTH_USER` and
> `BASIC_AUTH_PASS` in `.env` and restart. Do **not** put this on the public
> internet without a real auth proxy and TLS.

---

## 6. Switch to the production Instacart key

Use this only after you've confirmed everything works against the dev key.

1. Create a production key in the Instacart developer portal.
2. SSH to the Pi and edit `/home/pi/instacart-staples/.env`:
   ```env
   INSTACART_API_KEY=keys.<your_prod_key>
   INSTACART_ENV=prod
   ```
3. Restart: `sudo systemctl restart instacart-staples`.
4. **Production smoke test:** click **Run now** on a real schedule with one
   cheap, unambiguous item (a single carton of milk, say). Open the URL in
   the Instacart app and confirm the line item is pre-populated against
   your real retailer. Don't check out yet — just verify the cart looks right.

---

## 7. Backups

The whole app's state lives in a single SQLite file: `data/app.db`. Back it
up nightly. A simple cron entry:

```cron
# crontab -e   (as user pi)
30 3 * * *  cp /home/pi/instacart-staples/data/app.db /home/pi/backups/app.db.$(date +\%F)
```

Optionally also rotate / push to off-Pi storage (Dropbox, Backblaze, etc.).

To restore: stop the service, drop the file in place, start the service.
APScheduler reads the schedules table on startup and re-registers all jobs.

---

## 8. Troubleshooting

| Symptom | Likely cause |
|---|---|
| 401 from Instacart | Bad API key, or using a prod key against the dev base URL (or vice versa). Check `INSTACART_API_KEY` and `INSTACART_ENV`. |
| 404 from Instacart | Wrong base URL — should be `connect.dev.instacart.tools` for dev or `connect.instacart.com` for prod. The app picks based on `INSTACART_ENV`. |
| 429 from Instacart | Rate limited. The client retries once after `Retry-After`. If it persists, slow down your schedules. |
| `INSTACART_API_KEY is not configured` in an order's notes | `.env` not loaded, or key still says `keys.REPLACE_ME`. |
| ntfy notification never arrives | Topic mismatch (server + topic must match phone subscription exactly). Test with `curl -d "hi" https://ntfy.sh/<your-topic>`. |
| Schedule never fires | Schedule may be inactive, or a `custom_cron` expression is invalid. Check `journalctl -u instacart-staples -f`. |
| Manually re-trigger a missed run | Open the **Schedules** page → **Run now** on the schedule. Same code path as the cron-fired version. |

### Where logs go

- **systemd:** `journalctl -u instacart-staples -f`
- **Local dev:** stdout from `uvicorn`. Set `LOG_LEVEL=DEBUG` in `.env` for
  more detail.

### Database inspection

```bash
sqlite3 data/app.db
sqlite> .tables
sqlite> select id, name, last_run_at from schedules;
sqlite> select id, schedule_id, status, instacart_url from orders order by id desc limit 10;
```

---

## What's intentionally not in v1

- Paprika / recipe ingestion
- Automatic order placement (impossible — Instacart API requires a human to
  check out)
- Multi-user auth (single basic-auth credential only)
- Substitution preferences, calendar integration, spend tracking
