# Hosted deployment templates

Templates for self-hosting the Folioman server with Docker. The base stack
(app + scheduler + Postgres) lives in [`../../server/docker-compose.yml`](../../server/docker-compose.yml);
these add an optional TLS layer.

| File | Purpose |
|------|---------|
| `Caddyfile.example` | Caddy reverse-proxy config with automatic HTTPS. Copy to `server/Caddyfile` and set your domain. |
| `compose.caddy.yml` | Compose override that runs Caddy in front of the app. Layer it on the base stack. |
| `deploy.sh` | Builds the AMD64 image locally, transfers it over SSH, backs up Postgres, migrates, and safely restarts the app and singleton scheduler. |
| `deploy.env.example` | Host-specific deployment settings template. Copy it to the git-ignored `deploy.env`. |

Full walkthrough: [`docs/install-docker.md`](../../docs/install-docker.md).
For iPhone and Android, see [Install on a phone (PWA)](../../docs/install-docker.md#install-on-a-phone-pwa).
The same image and HTTPS address serve the browser and installed app.

Quick TLS bring-up (from the repo root, after `server/.env` is configured):

```bash
cp deploy/hosted/Caddyfile.example server/Caddyfile     # set FOLIOMAN_DOMAIN in server/.env
docker compose -f server/docker-compose.yml -f deploy/hosted/compose.caddy.yml up -d --build
```

The dev-only Postgres (`../dev-postgres.yml`) is unrelated to hosting — it's for
local server-mode work and the Postgres migration-parity check.

## Repeatable upgrades

Create the local, git-ignored configuration once:

```bash
cp deploy/hosted/deploy.env.example deploy/hosted/deploy.env
# Edit deploy.env with the SSH host, key, public health URL, and optional
# Lightsail settings.
```

Validate access without building or restarting the stack, then deploy whenever
the working tree is ready. The image is built from the current working tree,
including uncommitted changes, and is labelled with the current commit plus
`-dirty` when applicable.

```bash
./deploy/hosted/deploy.sh --check
./deploy/hosted/deploy.sh
```

The script preserves the remote `server/.env` and `server/Caddyfile`; secrets are
never copied from the development machine. It keeps one rollback image and the
latest five compressed pre-deploy database dumps by default. A failed migration
is not automatically reversed because reverting code without reverting its
database migration can be unsafe; the script prints the rollback image and dump
locations for manual recovery.
