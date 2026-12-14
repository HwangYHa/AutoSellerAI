#!/usr/bin/env bash
set -euo pipefail

ENV_FILE="${1:-.env.production}"
BACKUP_DIR="${AUTOSELLER_PREDEPLOY_BACKUP_DIR:-backups/predeploy}"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "[deploy] production env file not found: $ENV_FILE" >&2
  exit 2
fi

export AUTOSELLER_ENV_FILE="$ENV_FILE"

read_env() {
  local key="$1"
  local value
  value="$(grep -E "^${key}=" "$ENV_FILE" | tail -n1 | cut -d= -f2- || true)"
  printf '%s' "$value"
}

ENV_VALUE="$(read_env ENV)"
DOMAIN="$(read_env AUTOSELLER_DOMAIN)"
COOKIE_SECURE="$(read_env AUTOSELLER_COOKIE_SECURE)"

if [[ "$ENV_VALUE" != "production" ]]; then
  echo "[deploy] ENV must be production (current: ${ENV_VALUE:-missing})" >&2
  exit 2
fi
if [[ -z "$DOMAIN" || "$DOMAIN" == "localhost" || "$DOMAIN" == *.local ]]; then
  echo "[deploy] AUTOSELLER_DOMAIN must be a public production hostname" >&2
  exit 2
fi
if [[ "${COOKIE_SECURE,,}" != "true" ]]; then
  echo "[deploy] AUTOSELLER_COOKIE_SECURE must be true" >&2
  exit 2
fi

compose=(docker compose --env-file "$ENV_FILE")

echo "=== AutoSellerAI production deployment ==="
echo "[0/10] Validate Docker and Compose"
docker info >/dev/null
"${compose[@]}" --profile production config --quiet

echo "[1/10] Stop public HTTPS edge"
"${compose[@]}" --profile production stop edge >/dev/null 2>&1 || true

echo "[2/10] Start PostgreSQL and Redis only"
"${compose[@]}" up -d postgres redis

echo "[3/10] Wait for PostgreSQL"
for _ in {1..40}; do
  if "${compose[@]}" exec -T postgres pg_isready -U autoseller -d autoseller >/dev/null 2>&1; then
    break
  fi
  sleep 2
done
"${compose[@]}" exec -T postgres pg_isready -U autoseller -d autoseller >/dev/null

echo "[4/10] Pre-deploy backup + restore drill"
mkdir -p "$BACKUP_DIR"
python scripts/postgres_backup.py backup-and-drill --output-dir "$BACKUP_DIR"

echo "[5/10] Build application images"
"${compose[@]}" build

echo "[6/10] Upgrade database schema"
"${compose[@]}" up -d db-bootstrap
bootstrap_id="$("${compose[@]}" ps -q db-bootstrap)"
if [[ -z "$bootstrap_id" ]]; then
  echo "[deploy] db-bootstrap container not found" >&2
  exit 3
fi
bootstrap_code="$(docker inspect -f '{{.State.ExitCode}}' "$bootstrap_id")"
if [[ "$bootstrap_code" != "0" ]]; then
  "${compose[@]}" logs --tail=300 db-bootstrap
  echo "[deploy] database bootstrap failed" >&2
  exit 3
fi

echo "[7/10] Start internal application stack (edge remains stopped)"
services=(
  autoseller seller-api web-console
  seller-worker image-worker seller-dangerous-worker
  outbox-dispatcher seller-scheduler
  social-api threads-worker threads-scheduler
)
"${compose[@]}" up -d --force-recreate "${services[@]}"

echo "[8/10] Wait for internal health"
for _ in {1..60}; do
  api_ok=0
  web_ok=0
  social_ok=0
  curl -fsS http://127.0.0.1:8001/health >/dev/null 2>&1 && api_ok=1 || true
  curl -fsS http://127.0.0.1:3000/ >/dev/null 2>&1 && web_ok=1 || true
  curl -fsS http://127.0.0.1:8000/health >/dev/null 2>&1 && social_ok=1 || true
  if [[ "$api_ok" == "1" && "$web_ok" == "1" && "$social_ok" == "1" ]]; then
    break
  fi
  sleep 3
done
curl -fsS http://127.0.0.1:8001/health >/dev/null
curl -fsS http://127.0.0.1:3000/ >/dev/null
curl -fsS http://127.0.0.1:8000/health >/dev/null

echo "[9/10] Enforce strict production readiness before public exposure"
"${compose[@]}" exec -T seller-api python scripts/production_readiness.py --strict

echo "[10/10] Start HTTPS edge and verify public health"
"${compose[@]}" --profile production up -d edge
for _ in {1..40}; do
  if curl -fsS "https://$DOMAIN/health" >/dev/null 2>&1; then
    echo "[deploy] public HTTPS health is ready"
    "${compose[@]}" --profile production ps
    echo "[deploy] SUCCESS https://$DOMAIN"
    exit 0
  fi
  sleep 3
done

"${compose[@]}" --profile production logs --tail=200 edge
echo "[deploy] HTTPS edge failed verification; stopping edge" >&2
"${compose[@]}" --profile production stop edge || true
exit 4
