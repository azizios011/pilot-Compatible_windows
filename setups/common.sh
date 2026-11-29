set -euo pipefail

export MARIADB_VERSION="${MARIADB_VERSION:-11.8.6}"
export REDIS_VERSION="${REDIS_VERSION:-8.0.5}"
export YARN_VERSION="${YARN_VERSION:-1.22.22}"

# axeane: Keep Azure's runtime pins separate from the Ubuntu nvm toolchain.
if [ "${AXEANE_SETUP_NAME:-ubuntu}" = "azurelinux4" ]; then
    export PYTHON_VERSION="${PYTHON_VERSION:-3.14.6}"
    export NODE_VERSION="${NODE_VERSION:-24.19.0}"
    export PNPM_VERSION="${PNPM_VERSION:-11.24.0}"
else
    export NODE_VERSION="${NODE_VERSION:-26.13.1}"
    export NPM_VERSION="${NPM_VERSION:-12.2.3}"
    export PNPM_VERSION="${PNPM_VERSION:-12.21.0}"
    export NVM_VERSION="${NVM_VERSION:-0.41.0}"
fi

axeane_log() {
    printf '\n==> %s\n' "$*"
}

axeane_ok() {
    printf '[+] %s\n' "$*"
}

axeane_warn() {
    printf '[!] %s\n' "$*" >&2
}

axeane_die() {
    printf '[x] %s\n' "$*" >&2
    exit 1
}

axeane_check_equal() {
    local name="$1" expected="$2" actual="$3"
    if [ "$actual" = "$expected" ]; then
        axeane_ok "$name $actual"
        return 0
    fi
    axeane_warn "$name: wanted $expected, got '${actual:-missing}'"
    return 1
}

axeane_check_contains() {
    local name="$1" expected="$2" needle="$3" actual="$4"
    case "$actual" in
        *"$needle"*) axeane_ok "$name $expected"; return 0 ;;
    esac
    axeane_warn "$name: wanted $expected, got '${actual:-missing}'"
    return 1
}

verify_databases() {
    local failures=0 actual
    if ! actual=$(mariadb --version 2>/dev/null); then actual=""; fi
    axeane_check_contains MariaDB "$MARIADB_VERSION" "$MARIADB_VERSION-MariaDB" "$actual" || failures=1
    if ! actual=$(redis-server --version 2>/dev/null); then actual=""; fi
    axeane_check_contains Redis "$REDIS_VERSION" "v=$REDIS_VERSION " "$actual" || failures=1
    [ "$failures" -eq 0 ]
}

verify() {
    local failures=0 actual nvm_directory

    verify_databases || failures=1
    if [ "${AXEANE_SETUP_NAME:-ubuntu}" = "azurelinux4" ]; then
        if ! actual=$(python3 --version 2>/dev/null); then actual=""; fi
        actual="${actual#Python }"
        axeane_check_equal Python "$PYTHON_VERSION" "$actual" || failures=1
        if ! actual=$(node --version 2>/dev/null); then actual=""; fi
        axeane_check_equal Node "v$NODE_VERSION" "$actual" || failures=1
        if ! actual=$(npm --version 2>/dev/null); then actual=""; fi
        [ -n "$actual" ] || { axeane_warn "npm is missing"; failures=1; }
        if ! actual=$(yarn --version 2>/dev/null); then actual=""; fi
        axeane_check_equal Yarn "$YARN_VERSION" "$actual" || failures=1
        if ! actual=$(pnpm --version 2>/dev/null); then actual=""; fi
        axeane_check_equal pnpm "$PNPM_VERSION" "$actual" || failures=1
        [ "$failures" -eq 0 ]
        return
    fi

    if ! actual=$(node --version 2>/dev/null); then actual=""; fi
    axeane_check_equal Node "v$NODE_VERSION" "$actual" || failures=1
    if ! actual=$(npm --version 2>/dev/null); then actual=""; fi
    axeane_check_equal npm "$NPM_VERSION" "$actual" || failures=1
    if ! actual=$(yarn --version 2>/dev/null); then actual=""; fi
    axeane_check_equal Yarn "$YARN_VERSION" "$actual" || failures=1
    if ! actual=$(pnpm --version 2>/dev/null); then actual=""; fi
    axeane_check_equal pnpm "$PNPM_VERSION" "$actual" || failures=1

    nvm_directory="${NVM_DIR:-$HOME/.nvm}"
    if [ -s "$nvm_directory/nvm.sh" ]; then
        if ! actual=$(NVM_DIR="$nvm_directory" bash -c 'set +u; . "$NVM_DIR/nvm.sh"; nvm --version' 2>/dev/null); then
            actual=""
        fi
    else
        actual=""
    fi
    axeane_check_equal nvm "$NVM_VERSION" "$actual" || failures=1

    [ "$failures" -eq 0 ]
}

axeane_handle_check() {
    if [ "${1:-}" = "--check" ]; then
        [ "$#" -eq 1 ] || axeane_die "--check cannot be combined with setup arguments."
        verify
        exit $?
    fi
}
