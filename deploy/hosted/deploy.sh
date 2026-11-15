#!/usr/bin/env bash

set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
CONFIG_FILE="${FOLIOMAN_DEPLOY_CONFIG:-$SCRIPT_DIR/deploy.env}"

usage() {
  cat <<'EOF'
Build and deploy Folioman to an existing Docker Compose host.

Usage:
  ./deploy/hosted/deploy.sh
  ./deploy/hosted/deploy.sh --check

Configuration is loaded from deploy/hosted/deploy.env by default. Copy
deploy.env.example to deploy.env and fill in the host-specific values.

Options:
  --check  Validate local tools, configuration, SSH, and remote files only.
  --help   Show this help.
EOF
}

MODE="deploy"
case "${1:-}" in
  "") ;;
  --check) MODE="check" ;;
  --help|-h) usage; exit 0 ;;
  *) usage >&2; exit 2 ;;
esac

if [[ -f "$CONFIG_FILE" ]]; then
  # shellcheck disable=SC1090
  source "$CONFIG_FILE"
fi

DEPLOY_HOST="${FOLIOMAN_DEPLOY_HOST:-}"
SSH_KEY="${FOLIOMAN_DEPLOY_SSH_KEY:-}"
REMOTE_DIR="${FOLIOMAN_DEPLOY_REMOTE_DIR:-folioman}"
HEALTH_URL="${FOLIOMAN_DEPLOY_HEALTH_URL:-}"
PLATFORM="${FOLIOMAN_DEPLOY_PLATFORM:-linux/amd64}"
TRANSFER_IMAGE="${FOLIOMAN_DEPLOY_TRANSFER_IMAGE:-folioman-self:deploy}"
REMOTE_IMAGE="${FOLIOMAN_DEPLOY_REMOTE_IMAGE:-folioman-self:local}"
ROLLBACK_IMAGE="${FOLIOMAN_DEPLOY_ROLLBACK_IMAGE:-folioman-self:rollback}"
BACKUP_KEEP="${FOLIOMAN_DEPLOY_BACKUP_KEEP:-5}"
MANAGE_FIREWALL="${FOLIOMAN_DEPLOY_MANAGE_SSH_FIREWALL:-0}"
CLOSE_PREVIOUS_RULES="${FOLIOMAN_DEPLOY_CLOSE_PREVIOUS_SSH_RULES:-0}"
LIGHTSAIL_INSTANCE="${FOLIOMAN_LIGHTSAIL_INSTANCE:-}"
AWS_REGION="${FOLIOMAN_AWS_REGION:-}"
AWS_CLI="${FOLIOMAN_AWS_CLI:-aws}"

fail() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}

require_command() {
  command -v "$1" >/dev/null 2>&1 || fail "required command not found: $1"
}

[[ -n "$DEPLOY_HOST" ]] || fail "set FOLIOMAN_DEPLOY_HOST in $CONFIG_FILE"
[[ "$REMOTE_DIR" != *[[:space:]]* ]] || fail "FOLIOMAN_DEPLOY_REMOTE_DIR cannot contain spaces"
[[ "$BACKUP_KEEP" =~ ^[1-9][0-9]*$ ]] || fail "FOLIOMAN_DEPLOY_BACKUP_KEEP must be positive"

require_command docker
require_command ssh
require_command scp
require_command gzip
require_command curl

[[ -f "$REPO_ROOT/server/Dockerfile" ]] || fail "run this script from the Folioman checkout"
[[ -f "$REPO_ROOT/server/docker-compose.yml" ]] || fail "server/docker-compose.yml is missing"
[[ -f "$REPO_ROOT/deploy/hosted/compose.caddy.yml" ]] || fail "hosted Compose override is missing"
[[ -z "$SSH_KEY" || -f "$SSH_KEY" ]] || fail "SSH key not found: $SSH_KEY"

SSH_ARGS=(
  -o BatchMode=yes
  -o ConnectTimeout=10
  -o ServerAliveInterval=15
  -o ServerAliveCountMax=4
)
if [[ -n "$SSH_KEY" ]]; then
  SSH_ARGS+=( -i "$SSH_KEY" )
fi

PREVIOUS_SSH_CIDRS=()
CURRENT_SSH_CIDR=""

prepare_lightsail_firewall() {
  [[ "$MANAGE_FIREWALL" == "1" ]] || return 0
  [[ -n "$LIGHTSAIL_INSTANCE" ]] || fail "set FOLIOMAN_LIGHTSAIL_INSTANCE"
  [[ -n "$AWS_REGION" ]] || fail "set FOLIOMAN_AWS_REGION"
  [[ -x "$AWS_CLI" ]] || command -v "$AWS_CLI" >/dev/null 2>&1 || fail "AWS CLI not found: $AWS_CLI"

  local current_ip previous
  current_ip="$(curl -fsS https://checkip.amazonaws.com | tr -d '[:space:]')"
  [[ "$current_ip" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "could not determine public IPv4 address"
  CURRENT_SSH_CIDR="$current_ip/32"

  previous="$("$AWS_CLI" lightsail get-instance-port-states \
    --instance-name "$LIGHTSAIL_INSTANCE" \
    --region "$AWS_REGION" \
    --query 'portStates[?fromPort==`22`].cidrs[][]' \
    --output text)"
  if [[ -n "$previous" && "$previous" != "None" ]]; then
    read -r -a PREVIOUS_SSH_CIDRS <<< "$previous"
  fi

  "$AWS_CLI" lightsail open-instance-public-ports \
    --instance-name "$LIGHTSAIL_INSTANCE" \
    --region "$AWS_REGION" \
    --port-info "fromPort=22,toPort=22,protocol=tcp,cidrs=$CURRENT_SSH_CIDR" \
    --query 'operation.status' \
    --output text
}

close_previous_lightsail_rules() {
  [[ "$MANAGE_FIREWALL" == "1" && "$CLOSE_PREVIOUS_RULES" == "1" ]] || return 0

  local cidr
  for cidr in "${PREVIOUS_SSH_CIDRS[@]}"; do
    [[ "$cidr" == "$CURRENT_SSH_CIDR" ]] && continue
    [[ "$cidr" == */32 ]] || continue
    "$AWS_CLI" lightsail close-instance-public-ports \
      --instance-name "$LIGHTSAIL_INSTANCE" \
      --region "$AWS_REGION" \
      --port-info "fromPort=22,toPort=22,protocol=tcp,cidrs=$cidr" \
      --query 'operation.status' \
      --output text
  done
}

prepare_lightsail_firewall

printf 'Checking SSH and hosted deployment files...\n'
ssh "${SSH_ARGS[@]}" "$DEPLOY_HOST" bash -s -- "$REMOTE_DIR" <<'REMOTE_CHECK'
set -Eeuo pipefail
remote_dir="$1"
test -d "$remote_dir"
test -f "$remote_dir/server/.env"
test -f "$remote_dir/server/Caddyfile"
test -f "$remote_dir/deploy/hosted/compose.caddy.yml"
command -v docker >/dev/null
docker compose version >/dev/null
REMOTE_CHECK

if [[ "$MODE" == "check" ]]; then
  printf 'Deployment preflight passed.\n'
  close_previous_lightsail_rules
  exit 0
fi

docker info >/dev/null 2>&1 || fail "Docker is not running; start Docker Desktop and retry"

cd "$REPO_ROOT"
REVISION="$(git rev-parse --short HEAD 2>/dev/null || printf 'unknown')"
if [[ -n "$(git status --porcelain 2>/dev/null || true)" ]]; then
  REVISION="$REVISION-dirty"
fi
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"

printf 'Building %s for %s from %s...\n' "$TRANSFER_IMAGE" "$PLATFORM" "$REVISION"
docker build \
  --platform "$PLATFORM" \
  --label "org.opencontainers.image.revision=$REVISION" \
  -f server/Dockerfile \
  -t "$TRANSFER_IMAGE" \
  .

printf 'Transferring image to %s...\n' "$DEPLOY_HOST"
docker save "$TRANSFER_IMAGE" \
  | gzip -1 \
  | ssh "${SSH_ARGS[@]}" "$DEPLOY_HOST" 'gunzip | docker load'

printf 'Updating hosted deployment manifests (server/.env is preserved)...\n'
ssh "${SSH_ARGS[@]}" "$DEPLOY_HOST" \
  "mkdir -p '$REMOTE_DIR/server' '$REMOTE_DIR/deploy/hosted'"
scp "${SSH_ARGS[@]}" \
  server/docker-compose.yml \
  server/.env.example \
  "$DEPLOY_HOST:$REMOTE_DIR/server/"
scp "${SSH_ARGS[@]}" \
  deploy/hosted/compose.caddy.yml \
  "$DEPLOY_HOST:$REMOTE_DIR/deploy/hosted/"

printf 'Backing up the database and deploying app + scheduler...\n'
ssh "${SSH_ARGS[@]}" "$DEPLOY_HOST" bash -s -- \
  "$REMOTE_DIR" "$TRANSFER_IMAGE" "$REMOTE_IMAGE" "$ROLLBACK_IMAGE" "$TIMESTAMP" "$BACKUP_KEEP" <<'REMOTE_DEPLOY'
set -Eeuo pipefail

remote_dir="$1"
transfer_image="$2"
remote_image="$3"
rollback_image="$4"
timestamp="$5"
backup_keep="$6"

cd "$remote_dir"
compose=(
  docker compose
  -f server/docker-compose.yml
  -f deploy/hosted/compose.caddy.yml
)

"${compose[@]}" config >/dev/null
mkdir -p backups
backup_path="backups/pre-deploy-$timestamp.sql.gz"
db_id="$("${compose[@]}" ps -q db)"
if [[ -n "$db_id" && "$(docker inspect -f '{{.State.Running}}' "$db_id")" == "true" ]]; then
  "${compose[@]}" exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' \
    </dev/null \
    | gzip > "$backup_path"
  test -s "$backup_path"
  printf 'Database backup: %s/%s\n' "$remote_dir" "$backup_path"
else
  printf 'No running database container; skipping pre-deploy backup.\n'
fi

if docker image inspect "$remote_image" >/dev/null 2>&1; then
  docker image rm "$rollback_image" >/dev/null 2>&1 || true
  docker tag "$remote_image" "$rollback_image"
fi
docker tag "$transfer_image" "$remote_image"
docker image rm "$transfer_image" >/dev/null 2>&1 || true

if ! "${compose[@]}" up -d --no-build --no-deps --force-recreate app; then
  printf 'App deployment failed. Previous image: %s; database backup: %s\n' \
    "$rollback_image" "$backup_path" >&2
  exit 1
fi

healthy=0
for _ in $(seq 1 60); do
  if curl -fsS http://127.0.0.1:8000/api/health >/dev/null 2>&1; then
    healthy=1
    break
  fi
  sleep 2
done
if [[ "$healthy" != "1" ]]; then
  "${compose[@]}" logs --tail=100 app >&2
  printf 'App did not become healthy. Previous image: %s; database backup: %s\n' \
    "$rollback_image" "$backup_path" >&2
  exit 1
fi

"${compose[@]}" up -d --no-build --no-deps --force-recreate scheduler
sleep 2
"${compose[@]}" ps
"${compose[@]}" logs --tail=20 app scheduler

shopt -s nullglob
backups=(backups/pre-deploy-*.sql.gz)
remove_count=$((${#backups[@]} - backup_keep))
if ((remove_count > 0)); then
  for ((index = 0; index < remove_count; index++)); do
    rm -- "${backups[$index]}"
  done
fi
REMOTE_DEPLOY

if [[ -n "$HEALTH_URL" ]]; then
  printf 'Checking public health endpoint...\n'
  curl -fsS --max-time 20 "$HEALTH_URL"
  printf '\n'
fi

close_previous_lightsail_rules
printf 'Deployment completed successfully (%s).\n' "$REVISION"
