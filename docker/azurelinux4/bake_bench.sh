#!/usr/bin/env bash
set -euo pipefail

. /usr/local/lib/axeane/container_common.sh

ADMIN_PASSWORD_FILE=/run/secrets/admin_password
SITE_NAME_FILE=/run/secrets/site_name
APPS_FILE=/run/secrets/bench_apps
SITE_NAME="$(read_secret_value "$SITE_NAME_FILE" SITE_NAME dev.local)"
ADMIN_PASSWORD="$(read_secret_value "$ADMIN_PASSWORD_FILE" ADMIN_PASSWORD)"
APP_MANIFEST="$PILOT_DIR/pilot/axeane/forks.json"

[ -n "$ADMIN_PASSWORD" ] || container_error "Set ADMIN_PASSWORD in the admin_password build secret."
[[ "$SITE_NAME" =~ ^[A-Za-z0-9._-]+$ ]] || container_error "Invalid site name in the site_name build secret."

if [ ! -d "$MYSQL_DATADIR/mysql" ]; then
    mariadb-install-db --basedir=/opt/custom-runtimes/mariadb-11.8.6 \
        --datadir="$MYSQL_DATADIR" --auth-root-authentication-method=normal
fi
start_mariadb
trap container_cleanup EXIT INT TERM
run_database_helper prepare --password-file "$DB_PASSWORD_FILE"

(
    export AXEANE_ADMIN_PASSWORD="$ADMIN_PASSWORD"
    run_with_git_auth "$PILOT_DIR/bin/run" init "$BENCH_NAME"
)

APP_KEY_LIST="$("$PILOT_PYTHON" /usr/local/lib/axeane/resolve_apps.py \
    --apps-file "$APPS_FILE" --manifest "$APP_MANIFEST")"
APP_KEYS=()
if [ -n "$APP_KEY_LIST" ]; then
    mapfile -t APP_KEYS <<< "$APP_KEY_LIST"
fi
if [ "${#APP_KEYS[@]}" -gt 0 ]; then
    for app in "${APP_KEYS[@]}"; do
        run_with_git_auth "$PILOT_DIR/bin/run" -b "$BENCH_NAME" get-app "$app" --skip-assets
    done
fi

run_with_git_auth "$PILOT_DIR/bin/run" -b "$BENCH_NAME" site "$SITE_NAME" \
    --admin-password "$ADMIN_PASSWORD"
printf '%s\n' "$SITE_NAME" > "$PILOT_DIR/benches/$BENCH_NAME/config/axeane-site-name"
if [ "${#APP_KEYS[@]}" -gt 0 ]; then
    run_with_git_auth "$PILOT_DIR/bin/run" -b "$BENCH_NAME" install-app "$SITE_NAME" "${APP_KEYS[@]}"
fi
run_with_git_auth "$PILOT_DIR/bin/run" -b "$BENCH_NAME" use "$SITE_NAME"
run_with_git_auth "$PILOT_DIR/bin/run" -b "$BENCH_NAME" build

run_database_helper seal
run_database_helper stop
wait "$MARIADB_PID" 2>/dev/null || true
MARIADB_PID=""
trap - EXIT INT TERM
container_log "Baked bench '$BENCH_NAME' and site '$SITE_NAME'; the user-supplied DB password was not retained."
