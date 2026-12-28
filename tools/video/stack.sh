#!/usr/bin/env bash
# Starts the app for recording, the way the e2e tests run it: moto's S3 on :9000, the API on
# :8000 and the built web app on :3000, against a migrated database (MOS_* variables as in
# .github/workflows/ci.yml's e2e job). Waits until all three answer. Logs go to $LOGS.
#
#   tools/video/stack.sh start | stop
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
LOGS="${LOGS:-$ROOT/tools/video/work/logs}"
mkdir -p "$LOGS"

export MOS_ENVIRONMENT="${MOS_ENVIRONMENT:-ci}"
export MOS_DATABASE_URL="${MOS_DATABASE_URL:-postgresql+asyncpg://mos_app_user:mos_app@localhost:5432/mos}"
export MOS_MIGRATION_DATABASE_URL="${MOS_MIGRATION_DATABASE_URL:-postgresql+asyncpg://mos:mos@localhost:5432/mos}"
export MOS_REDIS_URL="${MOS_REDIS_URL:-redis://localhost:6379/0}"
export MOS_AUTH_DEV_SECRET="${MOS_AUTH_DEV_SECRET:-video-dev-secret-0123456789abcdef}"
export MOS_SESSION_SECRET="${MOS_SESSION_SECRET:-video-session-secret-0123456789abcdef}"
export MOS_API_URL=http://localhost:8000 MOS_WEB_URL=http://localhost:3000
export MOS_S3_ENDPOINT_URL=http://localhost:9000 MOS_UPLOAD_ORIGIN=http://localhost:9000
export MOS_PLATFORM_ADMIN_SUBJECTS="${MOS_PLATFORM_ADMIN_SUBJECTS:-[\"dev:operator@platform.test\"]}"
# Placeholder sign-in apps, so Connected accounts shows its real "Sign in with ..." buttons.
# Recordings never press them: nothing reaches Google or Meta.
export MOS_GOOGLE_OAUTH_CLIENT_ID="${MOS_GOOGLE_OAUTH_CLIENT_ID:-video-client.apps.googleusercontent.com}"
export MOS_GOOGLE_OAUTH_CLIENT_SECRET="${MOS_GOOGLE_OAUTH_CLIENT_SECRET:-video-placeholder}"
export MOS_META_APP_ID="${MOS_META_APP_ID:-000000000000000}"
export MOS_META_APP_SECRET="${MOS_META_APP_SECRET:-video-placeholder}"
# Two-step sign-in with local codes (refused in staging and production): the app writes
# "<number> <code>" lines to this file, and {code:<number>} in a script types the newest one.
export MOS_TWO_STEP_PROVIDER="${MOS_TWO_STEP_PROVIDER:-local}"
export MOS_SECOND_STEP_SMS="${MOS_SECOND_STEP_SMS:-local}"
export MOS_SECOND_STEP_WHATSAPP="${MOS_SECOND_STEP_WHATSAPP:-local}"
export MOS_SECOND_STEP_LOCAL_CODE_FILE="${MOS_SECOND_STEP_LOCAL_CODE_FILE:-$LOGS/second-step-codes.txt}"
# The sign-in page's buttons and company sign-in, as the e2e tests set them (locally every
# button leads to the dev sign-in, which recordings use through /auth/login).
export MOS_SIGN_IN_PROVIDERS="${MOS_SIGN_IN_PROVIDERS:-google,apple,microsoft}"
export MOS_COMPANY_SIGN_IN_PROVIDER="${MOS_COMPANY_SIGN_IN_PROVIDER:-local}"
export MOS_COMPANY_SIGN_IN_LOCAL_DOMAINS="${MOS_COMPANY_SIGN_IN_LOCAL_DOMAINS:-[\"sso.example.test\"]}"
export MOS_STOCK_TWIN="${MOS_STOCK_TWIN:-true}"
# Tracked links and pay pages print their own address on the page. A film shows the product's
# address there, not this machine's.
# MOS_FILM_ADDRESS is the one setting for that address (record.mjs reads it too).
export MOS_FILM_ADDRESS="${MOS_FILM_ADDRESS:-https://marketing.aertrip.com}"
export MOS_PAYMENT_PAGE_URL="${MOS_PAYMENT_PAGE_URL:-${MOS_FILM_ADDRESS}/pay}"
# The own sign-in screens' WorkOS API: a twin on :8020 (mos.iam.workos_twin; every code is
# 123456, the QR's key is JBSWY3DPEHPK3PXP). A video that films the own sign-in screens runs
# on the second web server below (:3001, MOS_SIGN_IN_MODE=own); the default stays the dev sign-in.
export MOS_AUTH_SESSION_CLIENT_ID="${MOS_AUTH_SESSION_CLIENT_ID:-client_E2E}"
export MOS_WORKOS_CLIENT_ID="${MOS_WORKOS_CLIENT_ID:-client_E2E}"
export MOS_WORKOS_API_KEY="${MOS_WORKOS_API_KEY:-sk_test_e2e}"
export MOS_WORKOS_API_URL="${MOS_WORKOS_API_URL:-http://localhost:8020}"
# The twin's two-step sign-in is Required: its sessions count for "Confirm it's you".
export MOS_AUTH_SESSION_REQUIRES_MFA="${MOS_AUTH_SESSION_REQUIRES_MFA:-true}"
# Recording only: a fixture opens pages far faster than a person, and each page asks for about
# 20 things, so the limit per signed-in person (600 a minute) would stop a film halfway.
export MOS_API_RATE_LIMIT_PER_MINUTE="${MOS_API_RATE_LIMIT_PER_MINUTE:-0}"
# Recording only: the stand-in picture provider returns these files instead of colour blocks.
export MOS_MEDIA_FAKE_SAMPLES="${MOS_MEDIA_FAKE_SAMPLES:-$ROOT/tools/video/fixtures/assets/generated}"

wait_for() {  # url, name
  for _ in $(seq 1 120); do
    if curl -fsS -o /dev/null "$1" 2>/dev/null; then return 0; fi
    sleep 1
  done
  echo "$2 did not start; see $LOGS" >&2
  return 1
}

kill_tree() {  # pid: the process and all it started (pnpm starts the web server as a grandchild)
  local child
  for child in $(pgrep -P "$1" 2>/dev/null); do kill_tree "$child"; done
  kill "$1" 2>/dev/null || true
}

case "${1:-start}" in
  start)
    # An app left over from an earlier start would answer for the new one, with the old build.
    for port in 9000 8020 8000 3000 3001; do
      if curl -sS -o /dev/null "http://localhost:$port/" 2>/dev/null; then
        echo "something already answers on :$port; run tools/video/stack.sh stop first" >&2
        exit 1
      fi
    done
    cd "$ROOT/apps/api"
    uv run moto_server -H 127.0.0.1 -p 9000 > "$LOGS/moto.log" 2>&1 &
    echo $! > "$LOGS/moto.pid"
    wait_for http://localhost:9000/ moto
    uv run python -m mos.cli storage-bootstrap > "$LOGS/storage.log" 2>&1
    uv run python -m mos.cli plans-sync --actor video > "$LOGS/plans.log" 2>&1
    uv run uvicorn mos.iam.workos_twin:app --port 8020 > "$LOGS/workos.log" 2>&1 &
    echo $! > "$LOGS/workos.pid"
    wait_for http://localhost:8020/sso/jwks/client_E2E "WorkOS twin"
    uv run uvicorn mos.main:app --port 8000 > "$LOGS/api.log" 2>&1 &
    echo $! > "$LOGS/api.pid"
    wait_for http://localhost:8000/healthz API
    cd "$ROOT/apps/web"
    pnpm start -p 3000 > "$LOGS/web.log" 2>&1 &
    echo $! > "$LOGS/web.pid"
    wait_for http://localhost:3000/ web
    # The same app with its own sign-in screens switched on, for a script with `sign_in: own`
    # (as apps/web/playwright.config.ts runs it for the browser tests).
    MOS_SIGN_IN_MODE=own MOS_WEB_URL=http://localhost:3001 pnpm start -p 3001 > "$LOGS/web-own.log" 2>&1 &
    echo $! > "$LOGS/web-own.pid"
    wait_for http://localhost:3001/ "web (own sign-in)"
    echo "app is up: http://localhost:3000 (own sign-in screens: http://localhost:3001)"
    ;;
  stop)
    for name in web-own web api workos moto; do
      if [ -f "$LOGS/$name.pid" ]; then kill_tree "$(cat "$LOGS/$name.pid")"; rm -f "$LOGS/$name.pid"; fi
    done
    ;;
esac
