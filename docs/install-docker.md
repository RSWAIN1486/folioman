# Self-hosting Folioman with Docker

Run the full Folioman server — the web UI and API on one origin, backed by
Postgres — on your own machine or VPS. This is the path for hosting Folioman for
yourself or a team; if you just want a local app on one computer, the
[desktop app](../BUILD.md) is simpler (no server, no Postgres, no login).

If what you want is specifically the **web UI on your own machine**, this is also
the shortest verified launch path: start Docker Desktop, bring up
`server/docker-compose.yml`, then open `http://127.0.0.1:8000/setup`.

> v1 ships **unsigned and ungated** — every feature is available, there are no
> paid tiers. Your data stays on your server; nothing phones home.

## What you'll run

Three containers, defined in [`server/docker-compose.yml`](../server/docker-compose.yml):

- **app** — gunicorn serving the SPA + API (Django + Django Ninja).
- **scheduler** — one worker that keeps NAVs and valuations fresh. **Never scale
  it past one** (see [valuation-scheduler.md](developer/valuation-scheduler.md)).
- **db** — Postgres 17, with a persistent data volume.

The app waits for the database, applies migrations on boot, then serves.

## Prerequisites

- A host with **Docker Engine 24+** and the **Compose v2** plugin
  (`docker compose version`).
- Outbound internet (the app fetches NAVs from public feeds).
- For HTTPS: a **domain name** with its DNS pointed at the host, and ports 80/443
  open.

## 1. Get the code

```bash
git clone https://github.com/codereverser/folioman
cd folioman
```

## 2. Configure secrets

Copy the sample env file and fill in the three required secrets:

```bash
cp server/.env.example server/.env
```

Generate the two keys and paste them into `server/.env`:

```bash
# FOLIOMAN_SECRET_KEY — signs sessions and JWTs
python3 -c "import secrets; print(secrets.token_urlsafe(64))"

# FOLIOMAN_FERNET_KEY — encrypts PANs at rest.
# BACK THIS UP — without it, already-encrypted data is unrecoverable.
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Then set:

- `FOLIOMAN_DB_PASSWORD` — any strong password (used by both the app and Postgres).
- `FOLIOMAN_ALLOWED_HOSTS` — comma-separated hostnames the browser will use, e.g.
  `folioman.example.com` (or `localhost,127.0.0.1` for a local trial).

`server/.env` is git-ignored. Keep it (and especially `FOLIOMAN_FERNET_KEY`) safe.

## 3. Start the stack

```bash
# macOS: start Docker Desktop first
open -a Docker
docker compose -f server/docker-compose.yml up -d --build
```

The first run builds the image (SPA build + Python deps), starts Postgres, applies
migrations, and serves. Check it's healthy:

```bash
docker compose -f server/docker-compose.yml ps          # all services "healthy"/"Up"
curl localhost:8000/api/health                          # {"status":"ok","database":"ok"}
```

For a purely local launch, open:

```txt
http://127.0.0.1:8000/setup
```

If port `8000` is already allocated, bind Folioman to an available local port:

```bash
FOLIOMAN_PORT=127.0.0.1:8001 docker compose -f server/docker-compose.yml up -d --build
```

Open `http://127.0.0.1:8001`. If the image just built successfully, use
`--no-build` in place of `--build` to reuse it.

### Optional local HTTPS with Caddy

Use the dedicated local override, not the hosted-domain override:

```bash
docker compose -f server/docker-compose.yml \
  -f deploy/local/compose.caddy.yml up -d --build

curl -k https://localhost/api/health
```

Open `https://localhost`. Caddy uses an internal development CA for loopback
HTTPS, so the browser will not trust it until its root certificate is added to
the local trust store. On macOS, copy the generated root certificate and
optionally trust it in the login keychain:

```bash
docker cp server-caddy-1:/data/caddy/pki/authorities/local/root.crt \
  /tmp/folioman-caddy-root.crt

security add-trusted-cert -r trustRoot \
  -k "$HOME/Library/Keychains/login.keychain-db" \
  /tmp/folioman-caddy-root.crt
```

The second command changes the current user's certificate trust settings and
may prompt for confirmation. Remove that certificate from Keychain Access when
local Caddy HTTPS is no longer needed.

The hosted override under `deploy/hosted/` is only for a public domain whose DNS
points at the server; it obtains and renews a publicly trusted certificate.

## 4. Create the first login

Server mode requires a login on every request. The **first time** you open the
app on a fresh server, it shows a setup screen to create the administrator
account — fill it in and you're signed in. No shell step needed.

On first boot the server prints a one-time **setup token** to its console; the
setup screen asks for it, so only someone who can see the server is able to create
the admin. Grab it from the logs:

```bash
docker compose -f server/docker-compose.yml logs app | grep -A4 "first-run setup"
```

This is meant for a server on your **local network** — quick to set up, but not an
open door. (Pin a fixed token by setting `FOLIOMAN_SETUP_TOKEN` in `server/.env`.)
For an **internet-exposed** host, prefer creating the admin from the shell instead:

If you'd rather create it from the shell (or script it):

```bash
docker compose -f server/docker-compose.yml exec app django-admin createsuperuser
```

Obtain a token directly from the API if you're scripting:

```bash
curl -X POST localhost:8000/api/auth/token/pair \
    -H 'Content-Type: application/json' \
    -d '{"username":"<username>","password":"<password>"}'
#  → {"access":"…","refresh":"…"}   — send as: Authorization: Bearer <access>
```

There is no self-signup endpoint, and the setup screen self-closes once the first
account exists — additional logins are created by the administrator.

### Resetting a password

Forgot the password, or need to rotate it? There's no email reset — change it from
the server shell:

```bash
docker compose -f server/docker-compose.yml exec app django-admin changepassword <username>
```

## 5. Verify it works

1. Sign in; the dashboard loads.
2. Import a CAS PDF; holdings appear and valuations populate within a minute (the
   scheduler picks up the recompute).
3. The capital-gains worksheet and family aggregate render.

## 6. HTTPS (optional but recommended)

For a public deployment, put Caddy in front for automatic Let's Encrypt TLS. Point
your domain's DNS at the host first, then:

```bash
# Set FOLIOMAN_DOMAIN=folioman.example.com (and add it to FOLIOMAN_ALLOWED_HOSTS)
# in server/.env, then:
cp deploy/hosted/Caddyfile.example server/Caddyfile
docker compose -f server/docker-compose.yml -f deploy/hosted/compose.caddy.yml up -d --build
```

Caddy provisions the certificate on boot; the app is then reachable at
`https://folioman.example.com`. See [`deploy/hosted/`](../deploy/hosted/README.md)
for deployment details.

## Install on a phone (PWA)

Use the same publicly trusted HTTPS address as the desktop browser. There is no
app-store download, new server, or separate portfolio database.

- **iPhone (Safari):** open Folioman, tap **Share > Add to Home Screen**, enable
  **Open as Web App** if offered, then tap **Add**.
- **Android (Chrome):** open Folioman and choose **Install Folioman** if shown,
  or use Chrome's menu: **Install and create shortcut > Install** (on some
  versions, **Add to Home screen > Install**).

Open the icon, sign in, and check the Investors page and a dashboard. Each device
may require its own sign-in. The app shell is cached for faster launch, but you
need a connection to use portfolio data. If Folioman offers a new version after
a deployment, accept the update when you are not editing anything.

To upload from your phone, tap **Import** in the bottom navigation and choose a
CAS/eCAS PDF or a broker tradebook (CSV/XLSX) from your device's files.

Investor and family records are scoped to the login that owns them. Installing
on another phone does not share records with a different login or create a new
user. A family group is for aggregating portfolios, not granting access.

If you change to a different hostname later, install from the new HTTPS address
on each phone and remove the old icon. The installation is tied to its origin,
not to the database backing it.

## Cash Flow: import an ICICI salary account

In the browser or phone PWA, go to **Import > Bank statement** or **Cash Flow >
Import statement**. Choose the investor who owns the account, select the ICICI
transaction-history export (`.xlsx`), and review the transaction dates and balance
check before confirming. Monthly, quarterly, yearly, and custom-range exports work
the same way (up to 3,000 rows per file). Overlapping dates are safe to re-import.
Only confirmed rows are saved; keep your original export separately.

Use **Cash Flow** to select an account and period. Use the arrows to move between
calendar months, quarters, half-years or years, or choose **Custom range** for
an inclusive start and end month. The chart counts all credits as
income, investment debits as invested, and other debits as spending. Left over is
income minus spending and investments, not the closing balance. Percentages are
shares of income and are omitted when income is zero.

Bank records are scoped to the owning login. The workbook is parsed in the browser,
the full account number is not stored, and transaction descriptions are encrypted
using the existing Folioman key. Back up the database and key together. No bank
credentials are used.

### Optional Cash Flow AI review

Set `GEMINI_API_KEY` in the backend environment (on the hosted server,
in `server/.env`), then restart the app. Optional **Import notes** are saved
encrypted per bank account and prefilled on future imports. Write one note per line,
such as `Transactions with MUTUAL FUN are investments` or
`Transactions with EXAMPLE EMPLOYER are salary`. Re-import to apply new notes to
rows already on file without adding duplicates. An import replaces rows within its
first and last transaction dates for that account, leaving dates outside intact.
To start over for particular months, use **Cash Flow → Remove months**.
Removal uses bank posting dates and keeps saved import notes.
To correct a total without deleting bank rows, click its bar and select transactions.
Move them between Income, Spending, and Invested, or exclude them from the chart.
Restore excluded transactions from their posting month. Re-importing identical rows
keeps these chart corrections.
Use **Add or edit tag** to label selected transactions. A tag appears in the
highlights when its total for the selected period and category reaches the minimum.
Set the minimum under
**Settings → General → Cash Flow highlights**. The default is ₹10,000.
Excluded transactions appear separately under their category in the bank posting
month, regardless of the threshold. They do not contribute to chart totals.
Use **Settings → General → Cash Flow tag rules** to label transactions by keyword
within Income, Spending, or Invested. Matching ignores case and punctuation,
prefers a full phrase, and can fall back to the first distinctive word.
Rules apply to existing and future transactions unless a manual tag overrides them. Rules do not change
any transaction category or amount and are not sent to an AI provider.
With no notes, only default rules run. A recognized salary posted within three
calendar days of the first counts toward that month unless the statement names
a different earned month.

With a Gemini key, the default is `gemini-4-hydrogen` with high thinking. Change
the model for your login in **Settings → General → Cash Flow AI**, or set the server
default with `FOLIOMAN_CASH_FLOW_GEMINI_MODEL`. Without a Gemini key, the default provider is
OpenRouter. Set `FOLIOMAN_CASH_FLOW_AI_PROVIDER=openrouter` to select it explicitly
and `OPENROUTER_API_KEY` to enable it. For OpenRouter, override its default
`~z-ai/glm-latest:free` with `FOLIOMAN_CASH_FLOW_AI_MODEL` if desired. A provider
error never switches models or providers automatically.

When notes are used, the selected provider receives the notes you entered and
limited signals for relevant debits and salary credits, not the workbook, raw bank
descriptions or exact amounts. Avoid putting personal identifiers in notes. Use a billing-enabled
Gemini project and check [Google's data handling terms](https://ai.google.dev/gemini-api/terms).
OpenRouter requests require zero-data-retention routing. If AI is unavailable, the
import still uses matching notes and default rules.

The chart honors explicit earned-month assignments. If two unassigned salary
payments post together and exactly one adjacent month on file has no salary,
the chart assigns the earlier payment to the previous month or the later payment
to the following month, as applicable. Ambiguous gaps are left as posted.
These adjustments do not change bank dates or balances.

## Backups

Your data lives in two places — back up both:

- **Database** (holdings, transactions, valuations):
  ```bash
  docker compose -f server/docker-compose.yml exec db \
      pg_dump -U folioman folioman > folioman-backup.sql
  ```
- **`FOLIOMAN_FERNET_KEY`** (in `server/.env`): store it somewhere safe and
  separate. Restoring a database dump without the matching key leaves PANs
  unrecoverable.

To restore: bring up a fresh stack with the **same** `FOLIOMAN_FERNET_KEY`, then
`psql … < folioman-backup.sql`.

## Upgrading

For a host that cannot build the image itself, configure and run the reusable
local deployment script documented in
[`deploy/hosted/README.md`](../deploy/hosted/README.md#repeatable-upgrades):

```bash
./deploy/hosted/deploy.sh --check
./deploy/hosted/deploy.sh
```

For a conventional Git checkout on a host with enough build capacity:

```bash
git pull
docker compose -f server/docker-compose.yml up -d --build
```

Migrations apply automatically on boot. The Postgres volume (`folioman_pgdata`)
persists across rebuilds, so data is retained.

## Operating

```bash
# logs
docker compose -f server/docker-compose.yml logs -f app
docker compose -f server/docker-compose.yml logs -f scheduler

# stop / start
docker compose -f server/docker-compose.yml down       # keeps the data volume
docker compose -f server/docker-compose.yml up -d

# DANGER: also delete the database volume (irreversible)
docker compose -f server/docker-compose.yml down -v
```

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `app` exits immediately, logs mention `ImproperlyConfigured` | A required secret is missing in `server/.env` (`FOLIOMAN_SECRET_KEY` / `FOLIOMAN_FERNET_KEY` / `FOLIOMAN_DB_PASSWORD`). The server fails closed on purpose. |
| Browser shows `Bad Request (400)` | The hostname isn't in `FOLIOMAN_ALLOWED_HOSTS`. Add it and restart. |
| `/api/health` returns 503 | The app can't reach Postgres. Check the `db` service is healthy and the `FOLIOMAN_DB_*` values match. |
| NAVs/valuations don't update | Check the `scheduler` service is running (`docker compose … ps`); there must be exactly one. |
| HTTPS certificate fails | DNS isn't pointing at the host yet, or ports 80/443 are blocked. Caddy needs both to complete the ACME challenge. |

## Configuration reference

All environment variables are documented in
[the developer reference](developer/README.md#environment-variables) and
[server/.env.example](../server/.env.example).
