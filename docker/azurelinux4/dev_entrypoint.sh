#!/usr/bin/env bash
set -euo pipefail

. /usr/local/lib/axeane/container_common.sh

start_mariadb
trap container_cleanup EXIT INT TERM
rotate_mariadb_password

socat TCP-LISTEN:8080,bind=0.0.0.0,reuseaddr,fork TCP:127.0.0.1:8000 &
WEB_PROXY_PID=$!
socat TCP-LISTEN:9001,bind=0.0.0.0,reuseaddr,fork TCP:127.0.0.1:9000 &
SOCKET_PROXY_PID=$!

if [ "$#" -eq 0 ]; then
    set -- start
fi
run_with_git_auth "$PILOT_DIR/bin/run" -b "$BENCH_NAME" "$@" &
MAIN_PID=$!
wait "$MAIN_PID"
