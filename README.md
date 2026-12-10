# Warehouse & Logistics dashboard

Daily board of trucks in and out of Nashua, Cantrina and Blue Dot for the warehouse
(Sean, Tsering, Staging) and logistics team. Hosted at **https://logistics.greenhouse.ca**.

- **Today (Warehouse)**: today's inbound and outbound trucks. Staff tick "Truck arrived" and "Received/Shipped".
- **Logistics movements**: calendar or list by pickup date, with pickup and delivery appointments.
  For Cantrina→Nashua trucks the Nashua appointment defaults to pickup + 2 h, editable in 24 h format.
- **Deliveries**: customer and Amazon deliveries, with follow-up checkboxes.
- **Refresh**: when data was last read, the review list, recent changes and the **sync log** (last 5 runs).
- **Deleted** (owner): trucks removed from the board; can be restored.
- **Reports** (owner): late arrivals at Nashua (red flag > 30 min after appointment) and receiving time, printable or CSV.
- **User rights** (owner): who may edit. Everyone else with a @greenhouse.ca account can view.

## How it works

```
 Request form (SharePoint) ─┐
 Vivek's mailbox (read-only)┴─> hourly refresh in Vivek's Claude session (pipeline/)
                                     │  ingest_refresh(token, trucks, meta)   ← supabase/ingest.sql
                                     ▼
                          Supabase "warehouse-logistics" (ca-central-1)
                          loads · docs · sync_log · app_users · pipeline_state
                                     ▲                         ▲
            FastAPI on Vercel (api/index.py) ──── service role key (server only)
            Microsoft SSO, @greenhouse.ca only        Render cron: sync/health_check.py
                                     ▲                (logs an alarm if the refresh stops)
                              browser (static/index.html + static/gh-runtime.js)
```

**Data refresh.** The truck list is built from the request form and from carrier,
3PL and supplier emails. Understanding those emails needs Claude, so the refresh runs
hourly (6:07 am–8:07 pm Toronto) as a scheduled task in Vivek's Claude session. It
follows `pipeline/REFRESH.md`, runs `pipeline/merge.py`, then saves the result to
Supabase through `ingest_refresh`. That function checks a token (only its hash is
stored) and refuses any save that would drop a truck id, because team ticks and edits
are keyed by truck id. Each run writes a `sync_log` row. Microsoft 365 is only ever read.

**Render cron.** `sync/health_check.py` runs hourly. If no refresh has succeeded for
2 hours during 6 am–9 pm Toronto, it writes a failed `health` row to `sync_log`. The
header then shows "Auto-refresh not working". It also deletes log rows older than 90 days.

**Rights.** Owner = `OWNER_EMAILS`. Editors = people the owner adds in "User rights"
(stored in `docs` access/editors). Viewers = any other @greenhouse.ca account.
The server checks every request (`logistics/rights.py`):

| Data | Read | Write |
|---|---|---|
| trucks, meta/sync, status, edits, lists, deleted, access, lateclear | signed in | status, edits, lists: editors and owner. Everything else: owner only |
| admin | owner | owner |

## Repository layout

| Path | What it is |
|---|---|
| `api/index.py` | Vercel entry point (ASGI) |
| `logistics/app.py` | FastAPI routes: `/login`, `/auth/start`, `/auth/callback`, `/logout`, `/`, `/data/loads.json`, `/api/*` |
| `logistics/auth.py` | MSAL sign-in, Greenhouse tenant and @greenhouse.ca check |
| `logistics/rights.py` | roles and per-collection read/write rules |
| `logistics/store.py` | Supabase REST access (service role, server side only) |
| `logistics/transform.py` | data shaping, stale-refresh detection (unit tested) |
| `static/index.html` | the board (Greenhouse brand: cream canvas, Green 700 ink, Chlorophyll highlight, Nunito/DM Mono fallbacks for Chapeau/Pangea) |
| `static/gh-runtime.js` | browser side of the API (live updates polled every 20 s) |
| `static/login.html` | Microsoft sign-in page |
| `sync/health_check.py` | Render cron job |
| `sync/push_rpc.py` | pushes a refresh through `ingest_refresh` (used by the Claude refresh) |
| `sync/ingest.py` | same push using the service role key (for running the pipeline on a server later) |
| `pipeline/` | refresh instructions and scripts (`REFRESH.md`, `parse_form.py`, `parse_conf.py`, `merge.py`). Email extracts live in Supabase `pipeline_state`, not in git |
| `supabase/schema.sql`, `supabase/ingest.sql` | all tables and functions |
| `tests/` | unit tests (`pytest`) |

## Run locally

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # fill in values; never commit .env
pytest
uvicorn api.index:app --reload --port 8000
```

For local sign-in, add `http://localhost:8000/auth/callback` to the Azure app and set
`AZURE_REDIRECT_URI` to it. The session cookie is HTTPS-only, so use a tunnel or test on
a Vercel preview.

## Environment variables

| Name | Where | Secret | Notes |
|---|---|---|---|
| `AZURE_TENANT_ID` | Vercel | no | Greenhouse tenant id |
| `AZURE_CLIENT_ID` | Vercel | no | "Greenhouse Dashboards" app |
| `AZURE_CLIENT_SECRET` | Vercel | **yes** | client secret of that app |
| `AZURE_REDIRECT_URI` | Vercel | no | `https://logistics.greenhouse.ca/auth/callback` (already set) |
| `ALLOWED_EMAIL_DOMAIN` | Vercel | no | `greenhouse.ca` (already set) |
| `SESSION_SECRET` | Vercel | **yes** | 64 random hex chars |
| `SUPABASE_URL` | Vercel, Render | no | `https://gcspqmwqvjcgchyknsco.supabase.co` (already set in Vercel) |
| `SUPABASE_SERVICE_ROLE_KEY` | Vercel, Render | **yes** | Supabase → Project settings → API keys |
| `OWNER_EMAILS` | Vercel | no | `vivek@greenhouse.ca` (already set) |
| `APP_TIMEZONE`, `STALE_AFTER_MINUTES`, `ACTIVE_HOURS` | Render (optional in Vercel) | no | defaults: America/Toronto, 120, 6-21 |

Mark the secrets as **Sensitive** in Vercel. They never go in the repo or the browser.

## Already done

- Supabase project **warehouse-logistics** (`gcspqmwqvjcgchyknsco`, ca-central-1) with
  `schema.sql` and `ingest.sql` applied. Row-level security is on with no policies, so the
  public key reads nothing. Loaded with the current 242 trucks, the team's ticks and
  edits, the editor list, the carrier list and the refresh state.
- Vercel project **warehouse-logistics-dashboard** in the Greenhouse team (functions in
  `yul1`, Montreal) with the non-secret variables above.
- The hourly refresh writes to Supabase as well as to the old Claude artifact board.
  Both run side by side until this site is live.

## IT deployment checklist

1. **Azure AD**: in the existing **Greenhouse Dashboards** app registration, add the redirect URI
   `https://logistics.greenhouse.ca/auth/callback` (platform: Web). No new API permissions:
   sign-in uses `User.Read` only.
2. **GitHub → Vercel**: create the repo `GreenhouseCanada/warehouse-logistics-dashboard`, push
   this code, then in Vercel → *warehouse-logistics-dashboard* → Settings → Git, connect it
   (production branch `main`).
3. **Vercel env vars**: add `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET`,
   `SESSION_SECRET` and `SUPABASE_SERVICE_ROLE_KEY` (Production + Preview), then redeploy.
4. **Render**: on the Greenhouse team account, *New → Blueprint*, choose this repo. `render.yaml`
   creates the cron job **warehouse-logistics-health**.
5. **Render env vars**: set `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` on that cron job.
6. **DNS (GoDaddy)**: add a CNAME `logistics` → `cname.vercel-dns.com`, and add the domain
   `logistics.greenhouse.ca` in Vercel → Domains.
7. **Registry**: add the dashboard to the IT dashboard registry: name *Warehouse & Logistics*,
   URL https://logistics.greenhouse.ca, owner Vivek (Logistics), data in Supabase
   *warehouse-logistics*, refresh hourly through the Claude scheduled task plus the Render health cron.

**Check after go-live:** sign in as a viewer and as Vivek. `/healthz` should show
`"configured": true`, and the Refresh tab's sync log should list the latest hourly run.
Then tell Vivek, and the old artifact refresh can be stopped.

## Security notes

- No credentials in code; everything comes from environment variables (`.env` is git-ignored).
- Every route except `/login`, `/auth/*` and `/healthz` requires a signed-in @greenhouse.ca session
  from the Greenhouse tenant. Writes are checked against the role server-side.
- The Supabase service role key is used only by the server and the cron job, never in the browser.
- The refresh token for `ingest_refresh` is stored only as a SHA-256 hash. To rotate it, see
  `supabase/ingest.sql`.
