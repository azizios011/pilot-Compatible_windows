#!/bin/sh
set -eu

BOOTSTRAP_REPO_URL="${AXEANE_BOOTSTRAP_REPO_URL:-https://github.com/azizios011/pilot-Compatible_windows.git}"
BOOTSTRAP_BRANCH="${AXEANE_BOOTSTRAP_BRANCH:-axeane_kompta}"
SETUP_NAME="${AXEANE_SETUP:-}"
CHECK_ONLY=0
BOOTSTRAP_DIR=""
GITHUB_TOKEN="${AXEANE_GITHUB_TOKEN:-}"
unset AXEANE_GITHUB_TOKEN
SUDO_PASS="${SUDO_PASS:-}"

usage() {
    printf '%s\n' "Usage: setup.sh [--setup ubuntu|azurelinux4] [--check]" >&2
}

detect_setup() {
    [ -r /etc/os-release ] || {
        printf '%s\n' "Cannot detect this distro: /etc/os-release is missing." >&2
        exit 1
    }
    # shellcheck disable=SC1091
    . /etc/os-release
    case "${ID:-}" in
        azurelinux) printf '%s\n' azurelinux4; return ;;
        ubuntu|debian) printf '%s\n' ubuntu; return ;;
    esac
    for distro in ${ID_LIKE:-}; do
        case "$distro" in
            ubuntu|debian) printf '%s\n' ubuntu; return ;;
        esac
    done
    printf '%s\n' "Unsupported distro '${ID:-unknown}' (ID_LIKE='${ID_LIKE:-}'). Choose --setup ubuntu or azurelinux4." >&2
    exit 1
}

run_as_root() {
    if [ "$(id -u)" -eq 0 ]; then
        "$@"
        return
    fi
    command -v sudo >/dev/null 2>&1 || {
        printf '%s\n' "sudo is required to install bootstrap tools." >&2
        exit 1
    }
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
            exit 1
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
}
# axeane: apt startup hook. Transient update jobs hold the dpkg lock on a
# freshly booted systemd host; wait for them, then stop without disabling.
axeane_pause_apt_jobs() {
    axeane_runner="$1"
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
ensure_bootstrap_tools() {
    missing=""
    for tool in bash git curl; do
        if ! command -v "$tool" >/dev/null 2>&1; then
            missing="$missing $tool"
        fi
    done
    [ -z "$missing" ] && return 0
    if [ "$CHECK_ONLY" -eq 1 ]; then
        printf '%s\n' "Cannot run --check; missing required command(s):$missing" >&2
        exit 1
    fi
    command -v apt-get >/dev/null 2>&1 || {
        printf '%s\n' "Cannot install bootstrap tools without apt-get:$missing" >&2
        exit 1
    }
    axeane_pause_apt_jobs run_as_root
    run_as_root apt-get -o DPkg::Lock::Timeout=600 update
    # The package names above are fixed command names, not user-provided input.
    # shellcheck disable=SC2086
    run_as_root env DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=600 install -y $missing
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --setup)
            [ "$#" -ge 2 ] || { usage; exit 2; }
            SETUP_NAME="$2"
            shift 2
            ;;
        --check) CHECK_ONLY=1; shift ;;
        *) usage; exit 2 ;;
    esac
done

[ -n "$SETUP_NAME" ] || SETUP_NAME="$(detect_setup)"
case "$SETUP_NAME" in
    ubuntu|azurelinux4) ;;
    *) printf '%s\n' "Unknown setup '$SETUP_NAME'; choose ubuntu or azurelinux4." >&2; exit 2 ;;
esac

if [ "$SETUP_NAME" = "ubuntu" ] && [ "$CHECK_ONLY" -eq 0 ]; then
    ensure_bootstrap_tools
elif ! command -v bash >/dev/null 2>&1; then
    printf '%s\n' "bash is required to run the Azure Linux 4 stub." >&2
    exit 1
fi

SOURCE_ROOT=""
case "$0" in
    */setup.sh)
        candidate="$(CDPATH= cd -P "$(dirname "$0")" && pwd)"
        if [ -f "$candidate/setups/common.sh" ]; then
            SOURCE_ROOT="$candidate"
        fi
        ;;
esac
if [ -z "$SOURCE_ROOT" ] && [ -f "./setups/common.sh" ] && [ -f "./pilot/axeane/forks.json" ]; then
    SOURCE_ROOT="$(pwd -P)"
fi

if [ -z "$SOURCE_ROOT" ]; then
    command -v git >/dev/null 2>&1 || {
        printf '%s\n' "git is required to fetch the setup files; clone the repository and run ./setup.sh." >&2
        exit 1
    }
    BOOTSTRAP_DIR="$(mktemp -d)"
    trap 'rm -rf "$BOOTSTRAP_DIR"' 0
    git clone --quiet --depth 1 --branch "$BOOTSTRAP_BRANCH" \
        "$BOOTSTRAP_REPO_URL" "$BOOTSTRAP_DIR/repository"
    chmod 755 "$BOOTSTRAP_DIR"
    SOURCE_ROOT="$BOOTSTRAP_DIR/repository"
fi

AXEANE_REPO_ROOT="$SOURCE_ROOT"
export AXEANE_REPO_ROOT
if [ "$CHECK_ONLY" -eq 1 ]; then
    bash "$SOURCE_ROOT/setups/$SETUP_NAME.sh" --check
elif [ "$SETUP_NAME" = "ubuntu" ]; then
    AXEANE_GITHUB_TOKEN="$GITHUB_TOKEN" bash "$SOURCE_ROOT/setups/$SETUP_NAME.sh"
else
    # axeane: Forward the optional token to the Azure Linux setup.
    AXEANE_GITHUB_TOKEN="$GITHUB_TOKEN" bash "$SOURCE_ROOT/setups/$SETUP_NAME.sh"
fi
