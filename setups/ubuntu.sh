#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="${AXEANE_REPO_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
. "$REPO_ROOT/setups/common.sh"
axeane_handle_check "$@"

BENCH_USER="${BENCH_USER:-frappe}"
GITHUB_TOKEN="${AXEANE_GITHUB_TOKEN:-}"
unset AXEANE_GITHUB_TOKEN
SUDO_PASS="${SUDO_PASS:-}"
SERVICE_POLICY="/usr/sbin/policy-rc.d"
SERVICE_GUARD_DIR=""
SERVICE_GUARD_ACTIVE=0
SERVICE_POLICY_EXISTED=0

run_privileged() {
    if [ "$(id -u)" -eq 0 ]; then
        "$@"
    else
        if [ -z "$SUDO_PASS" ] && sudo -n true 2>/dev/null; then
            sudo "$@"
            return
        fi
        if [ -z "$SUDO_PASS" ] && [ -r /dev/tty ]; then
            printf '[sudo] password for %s: ' "$(id -un)" > /dev/tty
            stty -echo < /dev/tty 2>/dev/null
            if ! IFS= read -r SUDO_PASS < /dev/tty; then
                stty echo < /dev/tty 2>/dev/null
                printf '\n' > /dev/tty
                return 1
            fi
            stty echo < /dev/tty 2>/dev/null
            printf '\n' > /dev/tty
            export SUDO_PASS
        fi
        if [ -n "$SUDO_PASS" ]; then
            printf '%s\n' "$SUDO_PASS" | sudo -S "$@"
        else
            sudo "$@"
        fi
    fi
}

# axeane: apt startup hook. Transient update jobs hold the dpkg lock on a
# freshly booted systemd host; wait for them, then stop without disabling.
axeane_pause_apt_jobs() {
    local axeane_runner="$1" axeane_unit axeane_deadline
    [ "${AXEANE_APT_HOOK_DONE:-0}" = "1" ] && return 0
    AXEANE_APT_HOOK_DONE=1
    export DEBIAN_FRONTEND=noninteractive
    command -v systemctl >/dev/null 2>&1 || return 0
    [ -d /run/systemd/system ] || return 0
    for axeane_unit in apt-daily.service apt-daily-upgrade.service unattended-upgrades.service unattended-upgrades; do
        axeane_deadline=$(( $(date +%s) + 120 ))
        while [ "$(systemctl is-active "$axeane_unit" 2>/dev/null || true)" = "active" ] && [ "$(date +%s)" -lt "$axeane_deadline" ]; do
            sleep 1
        done
        if [ "$(systemctl is-active "$axeane_unit" 2>/dev/null || true)" = "active" ]; then
            "$axeane_runner" systemctl stop "$axeane_unit" >/dev/null 2>&1 || true
        fi
    done
}
add_line_once() {
    local file="$1" line="$2"
    mkdir -p "$(dirname "$file")"
    touch "$file"
    grep -Fqx "$line" "$file" || printf '%s\n' "$line" >> "$file"
}

add_shell_paths() {
    local path_line='export PATH="$HOME/pilot/bin:$HOME/.local/bin:$PATH"'
    local nvm_lines
    nvm_lines=$'export NVM_DIR="${NVM_DIR:-$HOME/.nvm}"\n[ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh"'

    add_line_once "$HOME/.profile" "$path_line"
    add_line_once "$HOME/.bashrc" "$path_line"
    while IFS= read -r line || [ -n "$line" ]; do
        [ -n "$line" ] && add_line_once "$HOME/.profile" "$line"
    done <<< "$nvm_lines"
    while IFS= read -r line || [ -n "$line" ]; do
        [ -n "$line" ] && add_line_once "$HOME/.bashrc" "$line"
    done <<< "$nvm_lines"
    case "${SHELL##*/}" in
        zsh)
            add_line_once "$HOME/.zprofile" "$path_line"
            add_line_once "$HOME/.zshrc" "$path_line"
            while IFS= read -r line || [ -n "$line" ]; do
                [ -n "$line" ] && add_line_once "$HOME/.zprofile" "$line"
            done <<< "$nvm_lines"
            while IFS= read -r line || [ -n "$line" ]; do
                [ -n "$line" ] && add_line_once "$HOME/.zshrc" "$line"
            done <<< "$nvm_lines"
            ;;
        fish)
            add_line_once "$HOME/.config/fish/config.fish" 'fish_add_path "$HOME/pilot/bin" "$HOME/.local/bin" /usr/local/bin'
            ;;
    esac
}

restore_service_guard() {
    if [ "$SERVICE_GUARD_ACTIVE" -eq 1 ]; then
        run_privileged rm -f "$SERVICE_POLICY"
        if [ "$SERVICE_POLICY_EXISTED" -eq 1 ]; then
            run_privileged cp -a "$SERVICE_GUARD_DIR/original" "$SERVICE_POLICY"
        fi
        SERVICE_GUARD_ACTIVE=0
    fi
    if [ -n "$SERVICE_GUARD_DIR" ]; then
        rm -f "$SERVICE_GUARD_DIR/deny" "$SERVICE_GUARD_DIR/original"
        rmdir "$SERVICE_GUARD_DIR"
    fi
}

finish_service_guard() {
    local status=$?
    trap - EXIT
    if ! restore_service_guard; then
        status=1
    fi
    exit "$status"
}

prevent_system_service_start() {
    SERVICE_GUARD_DIR="$(mktemp -d)"
    trap finish_service_guard EXIT
    if run_privileged test -e "$SERVICE_POLICY" || run_privileged test -L "$SERVICE_POLICY"; then
        run_privileged cp -a "$SERVICE_POLICY" "$SERVICE_GUARD_DIR/original"
        SERVICE_POLICY_EXISTED=1
    fi
    printf '#!/bin/sh\nexit 101\n' > "$SERVICE_GUARD_DIR/deny"
    if ! run_privileged install -m 755 "$SERVICE_GUARD_DIR/deny" "$SERVICE_POLICY"; then
        run_privileged rm -f "$SERVICE_POLICY"
        if [ "$SERVICE_POLICY_EXISTED" -eq 1 ]; then
            run_privileged cp -a "$SERVICE_GUARD_DIR/original" "$SERVICE_POLICY"
        fi
        axeane_die "Could not prevent package scripts from starting system services."
    fi
    SERVICE_GUARD_ACTIVE=1
}

apt_install() {
    local axeane_attempt
    for axeane_attempt in 1 2 3; do
        if run_privileged env DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=600 install -y "$@"; then
            return 0
        fi
        if [ "$axeane_attempt" -lt 3 ]; then
            axeane_pause_apt_jobs run_privileged 2>/dev/null || true
            run_privileged apt-get -o DPkg::Lock::Timeout=600 update || true
            sleep 5
        fi
    done
    return 1
}

apt_candidate() {
    apt-cache policy "$1" 2>/dev/null | awk '/Candidate:/ {print $2}'
}
# axeane: write a text file through sudo without feeding sudo's stdin into `tee`.
write_privileged_file() {
    local destination="$1" content="$2" temporary
    temporary="$(mktemp)"
    printf '%s\n' "$content" > "$temporary"
    run_privileged install -d -m 755 "$(dirname "$destination")"
    run_privileged install -m 644 "$temporary" "$destination"
    rm -f "$temporary"
}

# axeane: derive the epoch-qualified version that apt actually offers.
apt_pin_version() {
    local package="$1" wanted="$2" candidate
    candidate="$(apt-cache policy "$package" 2>/dev/null | awk '/Candidate:/ {print $2; exit}')"
    if [ -z "$candidate" ] || [ "$candidate" = "(none)" ]; then
        candidate="$(apt-cache madison "$package" 2>/dev/null | awk -v wanted="$wanted" 'index($3, wanted) {print $3; exit}')"
    fi
    case "$candidate" in
        *"$wanted"*) printf '%s\n' "$candidate" ;;
        *) axeane_die "No $package candidate matches $wanted (got '${candidate:-none}')" ;;
    esac
}

installed_version() {
    dpkg-query -W -f='${Version}' "$1" 2>/dev/null || true
}

ubuntu_repo_details() {
    # shellcheck disable=SC1091
    . /etc/os-release
    DISTRO_ID="${ID:-}"
    if [ "$DISTRO_ID" != "ubuntu" ] && [ "$DISTRO_ID" != "debian" ]; then
        case " ${ID_LIKE:-} " in
            *" ubuntu "*) DISTRO_ID=ubuntu ;;
            *" debian "*) DISTRO_ID=debian ;;
            *) axeane_die "This setup requires Ubuntu or a Debian derivative." ;;
        esac
    fi
    CODENAME="${UBUNTU_CODENAME:-${VERSION_CODENAME:-}}"
    [ -n "$CODENAME" ] || axeane_die "Cannot detect the Ubuntu/Debian repository codename."
}

add_mariadb_repo() {
    ubuntu_repo_details
    local keyring="/etc/apt/keyrings/mariadb-keyring.pgp"
    local source="/etc/apt/sources.list.d/mariadb.list"
    local temporary
    run_privileged install -d -m 755 /etc/apt/keyrings
    temporary="$(mktemp)"
    curl -fsSL https://mariadb.org/mariadb_release_signing_key.pgp -o "$temporary"
    run_privileged install -m 644 "$temporary" "$keyring"
    rm -f "$temporary"
    temporary="$(mktemp)"
    printf 'deb [signed-by=%s] https://archive.mariadb.org/mariadb-%s/repo/%s %s main\n' \
        "$keyring" "$MARIADB_VERSION" "$DISTRO_ID" "$CODENAME" > "$temporary"
    run_privileged install -m 644 "$temporary" "$source"
    rm -f "$temporary"
}

add_redis_repo() {
    ubuntu_repo_details
    local keyring="/usr/share/keyrings/redis-archive-keyring.gpg"
    local raw temporary
    run_privileged install -d -m 755 /usr/share/keyrings
    raw="$(mktemp)"
    temporary="$(mktemp)"
    curl -fsSL https://packages.redis.io/gpg -o "$raw"
    gpg --batch --yes --dearmor -o "$temporary" "$raw"
    run_privileged install -m 644 "$temporary" "$keyring"
    rm -f "$raw" "$temporary"
    temporary="$(mktemp)"
    printf 'deb [signed-by=%s] https://packages.redis.io/deb %s main\n' \
        "$keyring" "$CODENAME" > "$temporary"
    run_privileged install -m 644 "$temporary" /etc/apt/sources.list.d/redis.list
    rm -f "$temporary"
}

install_pinned_databases() {
    local mariadb redis mariadb_pin redis_pin
    mariadb="$(installed_version mariadb-server)"
    redis="$(installed_version redis-server)"

    if [ -z "$mariadb" ]; then
        case "$(apt_candidate mariadb-server)" in
            *"$MARIADB_VERSION"*) ;;
            *) add_mariadb_repo ;;
        esac
    fi
    if [ -z "$redis" ]; then
        case "$(apt_candidate redis-server)" in
            *"$REDIS_VERSION"*) ;;
            *) add_redis_repo ;;
        esac
    fi

    run_privileged apt-get -o DPkg::Lock::Timeout=600 update
    mariadb_pin="$(apt_pin_version mariadb-server "$MARIADB_VERSION")"
    redis_pin="$(apt_pin_version redis-server "$REDIS_VERSION")"
    write_privileged_file /etc/apt/preferences.d/mariadb-pin \
        "$(printf 'Package: mariadb-server mariadb-client libmariadb-dev libmariadb-dev-compat\nPin: version %s\nPin-Priority: 1001' "$mariadb_pin")"
    write_privileged_file /etc/apt/preferences.d/redis-pin \
        "$(printf 'Package: redis-server redis-tools\nPin: version %s\nPin-Priority: 1001' "$redis_pin")"

    if [ -z "$mariadb" ]; then
        apt_install mariadb-server mariadb-client libmariadb-dev libmariadb-dev-compat
    else
        axeane_warn "MariaDB $mariadb is already installed; leaving the existing server unchanged."
        apt_install libmariadb-dev libmariadb-dev-compat
    fi
    if [ -z "$redis" ]; then
        apt_install redis-server redis-tools
    else
        axeane_warn "Redis $redis is already installed; leaving the existing server unchanged."
    fi
    verify_databases || axeane_die "MariaDB or Redis does not match the requested pin; refusing to continue."
}

install_base_packages() {
    axeane_pause_apt_jobs run_privileged
    run_privileged apt-get -o DPkg::Lock::Timeout=600 update
    apt_install bash git curl ca-certificates gnupg sudo python3 python3-pip python3-venv \
        python3-dev build-essential pkg-config libffi-dev libssl-dev util-linux
}

manifest_value() {
    python3 -c 'import json, sys; data = json.load(open(sys.argv[1], encoding="utf-8")); print(data[sys.argv[2]][sys.argv[3]][sys.argv[4]])' \
        "$REPO_ROOT/pilot/axeane/forks.json" "$1" "$2" "$3"
}

manifest_github_slug() {
    python3 -c 'import json, sys; from urllib.parse import urlsplit; repo = json.load(open(sys.argv[1], encoding="utf-8"))["tools"]["pilot"]["repo"]; print(urlsplit(repo).path.strip("/").removesuffix(".git"))' \
        "$REPO_ROOT/pilot/axeane/forks.json"
}

load_fork_defaults() {
    PILOT_REPO_URL="${PILOT_REPO_URL:-$(manifest_value tools pilot repo)}"
    PILOT_BRANCH="${PILOT_BRANCH:-$(manifest_value tools pilot branch)}"
    PILOT_GITHUB_SLUG="${PILOT_GITHUB_SLUG:-$(manifest_github_slug)}"
    export PILOT_REPO_URL PILOT_BRANCH PILOT_GITHUB_SLUG
}

install_node_tools() {
    export NVM_DIR="${NVM_DIR:-$HOME/.nvm}"
    if [ ! -s "$NVM_DIR/nvm.sh" ]; then
        curl -fsSL "https://raw.githubusercontent.com/nvm-sh/nvm/v${NVM_VERSION}/install.sh" | bash
    fi
    set +u
    # nvm.sh does not support nounset while it is being sourced.
    . "$NVM_DIR/nvm.sh"
    nvm install "$NODE_VERSION"
    nvm alias default "$NODE_VERSION"
    nvm use default >/dev/null
    npm install --global "npm@$NPM_VERSION"
    npm install --global corepack
    corepack enable
    corepack prepare "yarn@$YARN_VERSION" --activate
    corepack prepare "pnpm@$PNPM_VERSION" --activate
    set -u
}

expose_node_tools() {
    local home="$1" node_bin="$2" tool
    for tool in node npm npx corepack yarn pnpm; do
        [ -x "$node_bin/$tool" ] || axeane_die "Expected $tool at $node_bin/$tool after Node setup."
        if [ -e "/usr/local/bin/$tool" ] && [ ! -L "/usr/local/bin/$tool" ]; then
            axeane_die "Refusing to replace existing /usr/local/bin/$tool."
        fi
        run_privileged ln -sfn "$node_bin/$tool" "/usr/local/bin/$tool"
    done
    axeane_ok "Exposed the user's nvm tools through /usr/local/bin for systemd and sandboxed workloads."
    [ -d "$home" ] || axeane_die "User home not found: $home"
}

check_existing_pilot_checkout() {
    local pilot_dir="$HOME/pilot" remote branch
    [ -d "$pilot_dir/.git" ] || return 0
    remote="$(git -C "$pilot_dir" remote get-url origin)"
    branch="$(git -C "$pilot_dir" branch --show-current)"
    [ "$remote" = "$PILOT_REPO_URL" ] && [ "$branch" = "$PILOT_BRANCH" ] \
        || axeane_die "Existing $pilot_dir is not the manifest fork on $PILOT_BRANCH; move or back it up before setup."
    [ -z "$(git -C "$pilot_dir" status --porcelain)" ] \
        || axeane_die "Existing $pilot_dir has local changes; commit or back them up before setup."
}

install_pilot() {
    local pilot_dir="$HOME/pilot" launcher
    export AXEANE_PINNED_REPOS=1 PILOT_DEV=1
    export PATH="$HOME/.local/bin:$pilot_dir/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    check_existing_pilot_checkout
    export AXEANE_GITHUB_TOKEN="$GITHUB_TOKEN"
    PYTHONPATH="$REPO_ROOT${PYTHONPATH:+:$PYTHONPATH}" \
        python3 -m pilot.axeane.git_auth sh "$REPO_ROOT/install.sh" --dev
    unset AXEANE_GITHUB_TOKEN
    export PATH="$HOME/pilot/bin:$HOME/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

    for launcher in run repo; do
        if [ -e "$pilot_dir/bin/$launcher" ]; then
            chmod +x "$pilot_dir/bin/$launcher"
        else
            axeane_warn "$pilot_dir/bin/$launcher is not present yet; skipping."
        fi
    done
}

finish_user_setup() {
    add_shell_paths
    export PATH="$HOME/pilot/bin:$HOME/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    verify || axeane_die "One or more installed versions do not match the requested pins."
    command -v pilot >/dev/null 2>&1 || axeane_die "Pilot is not on PATH in this setup shell."
    axeane_log "Setup complete. Open a new shell, then run: pilot new my-bench"
}

run_as_bench_user() {
    local stage="$1" home
    home="$(getent passwd "$BENCH_USER" | cut -d: -f6)"
    [ -n "$home" ] && [ -d "$home" ] || axeane_die "Could not find the home directory for '$BENCH_USER'."
    command -v runuser >/dev/null 2>&1 || axeane_die "runuser is required to finish setup as '$BENCH_USER'."
    if [ "$stage" = "install" ]; then
        AXEANE_GITHUB_TOKEN="$GITHUB_TOKEN" runuser -u "$BENCH_USER" --preserve-environment -- env \
            HOME="$home" USER="$BENCH_USER" LOGNAME="$BENCH_USER" SHELL=/bin/bash \
            NVM_DIR="${NVM_DIR:-$home/.nvm}" BENCH_USER="$BENCH_USER" \
            AXEANE_REPO_ROOT="$REPO_ROOT" AXEANE_INTERNAL_STAGE="$stage" \
            PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
            bash "$REPO_ROOT/setups/ubuntu.sh"
        unset GITHUB_TOKEN
        return
    fi
    runuser -u "$BENCH_USER" --preserve-environment -- env \
        HOME="$home" USER="$BENCH_USER" LOGNAME="$BENCH_USER" SHELL=/bin/bash \
        NVM_DIR="${NVM_DIR:-$home/.nvm}" BENCH_USER="$BENCH_USER" \
        AXEANE_REPO_ROOT="$REPO_ROOT" AXEANE_INTERNAL_STAGE="$stage" \
        PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
        bash "$REPO_ROOT/setups/ubuntu.sh"
}

root_setup() {
    case "${AXEANE_STAGE:-all}" in
        ubuntu|all)
            install_base_packages
            prevent_system_service_start
            install_pinned_databases
            load_fork_defaults
            ;;
    esac
    if [ "${AXEANE_STAGE:-all}" = "ubuntu" ]; then
        return 0
    fi
    case "${AXEANE_STAGE:-all}" in
        pilot|all) ;;
        *) axeane_die "Unknown AXEANE_STAGE: ${AXEANE_STAGE}" ;;
    esac

    load_fork_defaults
    prevent_system_service_start
    export AXEANE_PINNED_REPOS=1 PILOT_DEV=1 BENCH_USER
    env -u AXEANE_GITHUB_TOKEN PILOT_REPO_URL="$PILOT_REPO_URL" PILOT_BRANCH="$PILOT_BRANCH" \
        sh "$REPO_ROOT/install.sh" --dev
    run_as_bench_user prepare
    local home node_bin
    home="$(getent passwd "$BENCH_USER" | cut -d: -f6)"
    node_bin="${NVM_DIR:-$home/.nvm}/versions/node/v$NODE_VERSION/bin"
    expose_node_tools "$home" "$node_bin"
    run_as_bench_user install
}

user_setup() {
    case "${AXEANE_STAGE:-all}" in
        ubuntu|all)
            install_base_packages
            prevent_system_service_start
            install_pinned_databases
            load_fork_defaults
            ;;
    esac
    if [ "${AXEANE_STAGE:-all}" = "ubuntu" ]; then
        return 0
    fi
    case "${AXEANE_STAGE:-all}" in
        pilot|all) ;;
        *) axeane_die "Unknown AXEANE_STAGE: ${AXEANE_STAGE}" ;;
    esac

    load_fork_defaults
    prevent_system_service_start
    install_node_tools
    expose_node_tools "$HOME" "$NVM_DIR/versions/node/v$NODE_VERSION/bin"
    install_pilot
    finish_user_setup
}

main() {
    case "${AXEANE_INTERNAL_STAGE:-}" in
        prepare)
            install_node_tools
            add_shell_paths
            ;;
        install)
            load_fork_defaults
            install_pilot
            finish_user_setup
            ;;
        "")
            if [ "$(id -u)" -eq 0 ]; then
                root_setup
            else
                user_setup
            fi
            ;;
        *) axeane_die "Unknown internal setup stage." ;;
    esac
}

main
