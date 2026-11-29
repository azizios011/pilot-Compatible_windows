#!/usr/bin/env bash
set -euo pipefail

. /usr/local/lib/axeane/container_common.sh

BENCH_DIR="$PILOT_DIR/benches/$BENCH_NAME"
SITE_NAME="${SITE_NAME:-$(<"$BENCH_DIR/config/axeane-site-name")}"

start_mariadb
trap container_cleanup EXIT INT TERM
rotate_mariadb_password
run_with_git_auth "$PILOT_DIR/bin/pilot" -b "$BENCH_NAME" frappe \
    --site "$SITE_NAME" set-config developer_mode 0
"$PILOT_PYTHON" /usr/local/lib/axeane/production_config.py "$BENCH_NAME"

supervisord -n -c "$BENCH_DIR/config/services/supervisord.conf" &
MAIN_PID=$!
wait "$MAIN_PID"
