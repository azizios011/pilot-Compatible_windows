#!/usr/bin/env bash
set -euo pipefail

PILOT_DIR="${PILOT_DIR:-$HOME/pilot}"
BENCH_NAME="${PILOT_BENCH:-frappe-bench}"
MYSQL_DATADIR="${MYSQL_DATADIR:-/var/lib/mysql}"
MYSQL_SOCKET="${MYSQL_SOCKET:-/run/mysqld/mysqld.sock}"
MYSQL_PID_FILE="${MYSQL_PID_FILE:-/run/mysqld/mysqld.pid}"
DB_PASSWORD_FILE="${DB_PASSWORD_FILE:-/run/secrets/db_password}"
DB_HELPER=/usr/local/lib/axeane/mariadb_config.py
PILOT_PYTHON="$PILOT_DIR/.admin-venv/bin/python"
MARIADB_PID=""
GITHUB_TOKEN=""
PILOT_REPO_URL=""

export PATH="$PILOT_DIR/bin:$HOME/.local/bin:/opt/custom-runtimes/python-3.14.6/bin:/opt/custom-runtimes/mariadb-11.8.6/bin:/opt/custom-runtimes/mariadb-11.8.6/sbin:/opt/custom-runtimes/redis-8.0.5/bin:/opt/custom-runtimes/node-24.19.0/bin:/usr/local/bin:$PATH"
export UV_PYTHON_PREFERENCE=only-system
export COREPACK_HOME=/opt/custom-runtimes/corepack
export PYTHONPATH="$PILOT_DIR"

container_log() {
    printf '[axeane] %s\n' "$*"
}

container_error() {
    printf '[axeane] ERROR: %s\n' "$*" >&2
    exit 1
}

read_secret_value() {
    local path="$1" key="$2" fallback="${3:-}" line value
    [ -r "$path" ] || { printf '%s' "$fallback"; return 0; }
    while IFS= read -r line || [ -n "$line" ]; do
        line="${line%$'\r'}"
        case "$line" in
            ""|\#*) continue ;;
        esac
        case "$line" in
            "$key="*) value="${line#*=}" ;;
            *=*) continue ;;
            *) value="$line" ;;
        esac
        case "$value" in
            ""|CHANGE_ME*|REPLACE_ME*) continue ;;
        esac
        printf '%s' "$value"
        return 0
    done < "$path"
    printf '%s' "$fallback"
}

load_git_auth() {
    PILOT_REPO_URL="$("$PILOT_PYTHON" -c \
        'from pilot.axeane.forks import ForkManifest; print(ForkManifest.load().tools["pilot"].repo)')"
    GITHUB_TOKEN="$(read_secret_value /run/secrets/gh_token AXEANE_GITHUB_TOKEN)"
    if [ -z "$GITHUB_TOKEN" ]; then
        GITHUB_TOKEN="$(read_secret_value /run/secrets/gh_token BENCH_GH_TOKEN)"
    fi
}

run_with_git_auth() {
    if [ -n "$GITHUB_TOKEN" ]; then
        AXEANE_GITHUB_TOKEN="$GITHUB_TOKEN" PILOT_REPO_URL="$PILOT_REPO_URL" \
            PYTHONPATH="$PILOT_DIR" \
            "$PILOT_PYTHON" -m pilot.axeane.git_auth "$@"
    else
        "$@"
    fi
}

run_database_helper() {
    "$PILOT_PYTHON" "$DB_HELPER" "$@"
}

start_mariadb() {
    local attempt
    if mariadb-admin --socket="$MYSQL_SOCKET" ping >/dev/null 2>&1; then
        container_log "MariaDB is already running."
        return 0
    fi
    [ -d "$MYSQL_DATADIR/mysql" ] || container_error "The baked MariaDB datadir is missing."
    rm -f "$MYSQL_SOCKET" "$MYSQL_PID_FILE"
    mariadbd --datadir="$MYSQL_DATADIR" --socket="$MYSQL_SOCKET" \
        --pid-file="$MYSQL_PID_FILE" --skip-networking=0 --bind-address=127.0.0.1 \
        --port=3306 --console >>/var/log/mysql/mariadb.log 2>&1 &
    MARIADB_PID=$!
    for attempt in $(seq 1 60); do
        if mariadb-admin --socket="$MYSQL_SOCKET" ping >/dev/null 2>&1; then
            container_log "MariaDB is ready."
            return 0
        fi
        sleep 1
    done
    container_error "MariaDB did not become ready; see /var/log/mysql/mariadb.log."
}

rotate_mariadb_password() {
    [ -r "$DB_PASSWORD_FILE" ] || container_error "Mount the db_password secret at $DB_PASSWORD_FILE."
    run_database_helper rotate --password-file "$DB_PASSWORD_FILE"
}

stop_mariadb() {
    [ -n "$MARIADB_PID" ] || return 0
    if kill -0 "$MARIADB_PID" 2>/dev/null; then
        if ! run_database_helper stop; then
            kill -TERM "$MARIADB_PID" 2>/dev/null || true
        fi
        wait "$MARIADB_PID" 2>/dev/null || true
    fi
    MARIADB_PID=""
}

container_cleanup() {
    local status=$?
    trap - EXIT INT TERM
    set +e
    if [ -n "${MAIN_PID:-}" ]; then
        kill -TERM "$MAIN_PID" 2>/dev/null
        wait "$MAIN_PID" 2>/dev/null
    fi
    if [ -n "${SOCKET_PROXY_PID:-}" ]; then
        kill "$SOCKET_PROXY_PID" 2>/dev/null
        wait "$SOCKET_PROXY_PID" 2>/dev/null
    fi
    if [ -n "${WEB_PROXY_PID:-}" ]; then
        kill "$WEB_PROXY_PID" 2>/dev/null
        wait "$WEB_PROXY_PID" 2>/dev/null
    fi
    stop_mariadb
    exit "$status"
}

load_git_auth
