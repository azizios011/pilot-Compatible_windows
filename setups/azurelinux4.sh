#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="${AXEANE_REPO_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
AXEANE_SETUP_NAME=azurelinux4
export AXEANE_SETUP_NAME
. "$REPO_ROOT/setups/common.sh"
axeane_handle_check "$@"

RUNTIME_ROOT=/opt/custom-runtimes
PYTHON_ROOT="$RUNTIME_ROOT/python-$PYTHON_VERSION"
PYTHON_BINARY="$PYTHON_ROOT/bin/python${PYTHON_VERSION%.*}"
MARIADB_ROOT="$RUNTIME_ROOT/mariadb-$MARIADB_VERSION"
REDIS_ROOT="$RUNTIME_ROOT/redis-$REDIS_VERSION"
NODE_ROOT="$RUNTIME_ROOT/node-$NODE_VERSION"
BENCH_USER="${BENCH_USER:-frappe}"
USER_UID="${AXEANE_USER_UID:-}"
PILOT_REPO_URL=""
PILOT_BRANCH=""
GITHUB_TOKEN="${AXEANE_GITHUB_TOKEN:-}"
unset AXEANE_GITHUB_TOKEN
USER_PASSWORD="${AXEANE_USER_PASSWORD:-}"
WORK_DIR=""

axeane_privileged() {
    if [ "$(id -u)" -eq 0 ]; then
        "$@"
    else
        command -v sudo >/dev/null 2>&1 || axeane_die "sudo is required to install Azure Linux packages."
        sudo -A "$@"
    fi
}

axeane_cleanup() {
    if [ -n "$WORK_DIR" ] && [ -d "$WORK_DIR" ]; then
        rm -rf "$WORK_DIR"
    fi
}

axeane_add_line() {
    local file="$1" line="$2"
    axeane_privileged mkdir -p "$(dirname "$file")"
    if ! axeane_privileged grep -Fqx "$line" "$file" 2>/dev/null; then
        printf '%s\n' "$line" | axeane_privileged tee -a "$file" >/dev/null
    fi
}

axeane_link_binary() {
    local source="$1" target="$2"
    [ -x "$source" ] || axeane_die "Expected executable is missing: $source"
    if [ -e "$target" ] && [ ! -L "$target" ]; then
        axeane_die "Refusing to replace existing non-symlink: $target"
    fi
    if [ -L "$target" ] && [ "$(readlink "$target")" = "$source" ]; then
        return 0
    fi
    axeane_privileged ln -sfn "$source" "$target"
}

axeane_systemd_booted() {
    [ -d /run/systemd/system ]
}

axeane_require_version() {
    local name="$1" expected="$2" command="$3" actual
    if ! actual=$("$command" --version 2>/dev/null); then
        axeane_die "$name is not available after installation."
    fi
    case "$actual" in
        *"$expected"*) ;;
        *) axeane_die "$name version mismatch: expected $expected, got $actual" ;;
    esac
}

# 1. Install base build tools and prepare the dedicated Pilot account.
packages() {
    local packages=(
        autoconf automake bison bzip2 bzip2-devel cmake cronie curl diffutils expat-devel
        findutils gawk gcc gcc-c++ gdbm-devel git glibc-devel gzip hostname iproute
        libaio-devel libedit-devel libevent-devel libffi-devel libtool libuuid-devel
        libxml2-devel libxcrypt-devel make ncurses-devel openssh-clients openssl-devel
        patch perl pkgconf-pkg-config procps-ng python3-devel readline-devel shadow-utils
        socat sqlite-devel sudo supervisor tar unzip util-linux which xz xz-devel zlib-devel
        mariadb-connector-c-devel
    )
    axeane_privileged dnf install -y "${packages[@]}"
    command -v git >/dev/null 2>&1 || axeane_die "git was not installed."
    command -v curl >/dev/null 2>&1 || axeane_die "curl was not installed."
    command -v bash >/dev/null 2>&1 || axeane_die "bash was not installed."

    if ! id "$BENCH_USER" >/dev/null 2>&1; then
        if [ -n "$USER_UID" ]; then
            if getent passwd "$USER_UID" >/dev/null 2>&1; then
                axeane_die "UID $USER_UID is already assigned; choose another AXEANE_USER_UID."
            fi
            axeane_privileged useradd --uid "$USER_UID" --create-home --shell /bin/bash "$BENCH_USER"
        else
            axeane_privileged useradd --create-home --shell /bin/bash "$BENCH_USER"
        fi
        axeane_privileged passwd -l "$BENCH_USER"
    fi
    if [ -n "$USER_PASSWORD" ]; then
        printf '%s:%s\n' "$BENCH_USER" "$USER_PASSWORD" | axeane_privileged chpasswd
        unset USER_PASSWORD
    fi
    axeane_privileged usermod -aG wheel "$BENCH_USER"
    axeane_privileged touch /etc/cron.allow
    axeane_privileged chmod 644 /etc/cron.allow

    WORK_DIR="$(mktemp -d)"
    trap axeane_cleanup EXIT
}

axeane_fetch_extract() {
    local url="$1" name="$2" archive
    archive="$WORK_DIR/$name.tar.gz"
    curl -fsSL --proto '=https' --tlsv1.2 "$url" -o "$archive"
    mkdir -p "$WORK_DIR/$name"
    tar -xzf "$archive" -C "$WORK_DIR/$name" --strip-components=1
}

axeane_install_python() {
    local source
    if [ -x "$PYTHON_BINARY" ]; then
        axeane_require_version Python "$PYTHON_VERSION" "$PYTHON_BINARY"
        return
    fi
    axeane_fetch_extract "https://www.python.org/ftp/python/$PYTHON_VERSION/Python-$PYTHON_VERSION.tgz" "python"
    source="$WORK_DIR/python"
    (cd "$source" && ./configure --prefix="$PYTHON_ROOT" --with-ensurepip=install && make -j"$(nproc)" && axeane_privileged make install)
}

axeane_install_mariadb() {
    local executable
    if [ -x "$MARIADB_ROOT/sbin/mariadbd" ]; then
        axeane_require_version MariaDB "$MARIADB_VERSION" "$MARIADB_ROOT/bin/mariadb"
        return
    fi
    axeane_fetch_extract "https://archive.mariadb.org/mariadb-$MARIADB_VERSION/source/mariadb-$MARIADB_VERSION.tar.gz" "mariadb"
    mkdir -p "$WORK_DIR/mariadb/build"
    (cd "$WORK_DIR/mariadb/build" && cmake .. -DCMAKE_INSTALL_PREFIX="$MARIADB_ROOT" -DWITHOUT_TOKUDB=ON -DWITHOUT_ROCKSDB=ON -DWITHOUT_S3_STORAGE_ENGINE=ON -DWITHOUT_WSREP=ON -DWITH_SSL=system -DWITH_ZLIB=system && make -j"$(nproc)" && axeane_privileged make install)
    executable="$MARIADB_ROOT/sbin/mariadbd"
    [ -x "$executable" ] || axeane_die "MariaDB source build did not install mariadbd."
}

axeane_install_redis() {
    if [ -x "$REDIS_ROOT/bin/redis-server" ]; then
        axeane_require_version Redis "$REDIS_VERSION" "$REDIS_ROOT/bin/redis-server"
        return
    fi
    axeane_fetch_extract "https://download.redis.io/releases/redis-$REDIS_VERSION.tar.gz" "redis"
    (cd "$WORK_DIR/redis" && make -j"$(nproc)" && axeane_privileged make PREFIX="$REDIS_ROOT" install)
}

axeane_install_node() {
    local arch archive extracted
    if [ -x "$NODE_ROOT/bin/node" ]; then
        axeane_require_version Node "v$NODE_VERSION" "$NODE_ROOT/bin/node"
        return
    fi
    case "$(uname -m)" in
        x86_64) arch=x64 ;;
        aarch64) arch=arm64 ;;
        *) axeane_die "Unsupported Node.js architecture: $(uname -m)" ;;
    esac
    archive="$WORK_DIR/node.tar.xz"
    curl -fsSL --proto '=https' --tlsv1.2 \
        "https://nodejs.org/dist/v$NODE_VERSION/node-v$NODE_VERSION-linux-$arch.tar.xz" -o "$archive"
    mkdir -p "$WORK_DIR/node"
    tar -xJf "$archive" -C "$WORK_DIR/node" --strip-components=1
    extracted="$WORK_DIR/node"
    axeane_privileged mkdir -p "$NODE_ROOT"
    axeane_privileged cp -a "$extracted/." "$NODE_ROOT/"
}

# 2. Build the pinned MariaDB source and expose stable host-service paths.
database() {
    axeane_install_mariadb
    axeane_privileged mkdir -p /usr/local/bin /etc/ld.so.conf.d
    printf '%s\n' "$MARIADB_ROOT/lib" | axeane_privileged tee /etc/ld.so.conf.d/axeane-mariadb.conf >/dev/null
    axeane_privileged ldconfig
    axeane_link_binary "$MARIADB_ROOT/bin/mariadb" /usr/local/bin/mariadb
    axeane_link_binary "$MARIADB_ROOT/bin/mariadb-admin" /usr/local/bin/mariadb-admin
    axeane_link_binary "$MARIADB_ROOT/bin/mariadb-install-db" /usr/local/bin/mariadb-install-db
    axeane_link_binary "$MARIADB_ROOT/sbin/mariadbd" /usr/local/bin/mariadbd
}

# 3. Build the pinned Redis source; do not start a system Redis service.
redis() {
    axeane_install_redis
    axeane_link_binary "$REDIS_ROOT/bin/redis-server" /usr/local/bin/redis-server
    axeane_link_binary "$REDIS_ROOT/bin/redis-cli" /usr/local/bin/redis-cli
}

# 4. Install pinned Python and Node toolchains without modifying system runtimes.
node() {
    axeane_install_python
    axeane_install_node
    axeane_link_binary "$PYTHON_BINARY" "/usr/local/bin/python${PYTHON_VERSION%.*}"
    axeane_link_binary "$PYTHON_BINARY" /usr/local/bin/python3
    axeane_link_binary "$NODE_ROOT/bin/node" /usr/local/bin/node
    axeane_link_binary "$NODE_ROOT/bin/npm" /usr/local/bin/npm
    axeane_link_binary "$NODE_ROOT/bin/npx" /usr/local/bin/npx
    axeane_link_binary "$NODE_ROOT/bin/corepack" /usr/local/bin/corepack
    axeane_privileged mkdir -p "$RUNTIME_ROOT/corepack"
    axeane_privileged chmod -R a+rX "$RUNTIME_ROOT/corepack"
    axeane_privileged env COREPACK_HOME="$RUNTIME_ROOT/corepack" PATH="$NODE_ROOT/bin:/usr/local/bin:/usr/bin:/bin" corepack enable
    axeane_privileged env COREPACK_HOME="$RUNTIME_ROOT/corepack" PATH="$NODE_ROOT/bin:/usr/local/bin:/usr/bin:/bin" corepack prepare "yarn@$YARN_VERSION" --activate
    axeane_privileged env COREPACK_HOME="$RUNTIME_ROOT/corepack" PATH="$NODE_ROOT/bin:/usr/local/bin:/usr/bin:/bin" corepack prepare "pnpm@$PNPM_VERSION" --activate
    axeane_link_binary "$NODE_ROOT/bin/yarn" /usr/local/bin/yarn
    axeane_link_binary "$NODE_ROOT/bin/pnpm" /usr/local/bin/pnpm

    axeane_privileged tee /etc/profile.d/axeane-runtimes.sh >/dev/null <<EOF
export PATH="$PYTHON_ROOT/bin:$MARIADB_ROOT/bin:$MARIADB_ROOT/sbin:$REDIS_ROOT/bin:$NODE_ROOT/bin:/usr/local/bin:\$PATH"
export UV_PYTHON_PREFERENCE=only-system
export COREPACK_HOME="$RUNTIME_ROOT/corepack"
EOF
    axeane_add_line /etc/bashrc 'source /etc/profile.d/axeane-runtimes.sh'
    export PATH="$PYTHON_ROOT/bin:$MARIADB_ROOT/bin:$MARIADB_ROOT/sbin:$REDIS_ROOT/bin:$NODE_ROOT/bin:/usr/local/bin:$PATH"
    export UV_PYTHON_PREFERENCE=only-system
}

axeane_manifest_fork() {
    local key="$1" value
    value=$(python3 - "$REPO_ROOT/pilot/axeane/forks.json" "$key" <<'PY'
import json
import sys

manifest = json.load(open(sys.argv[1], encoding="utf-8"))
entry = manifest["tools"].get(sys.argv[2])
if entry is None:
    raise SystemExit(f"Fork manifest has no tools.{sys.argv[2]} entry")
print(entry["repo"])
print(entry.get("branch", manifest["default_branch"]))
PY
    ) || axeane_die "Could not read the $key fork from pilot/axeane/forks.json."
    PILOT_REPO_URL="$(printf '%s\n' "$value" | sed -n '1p')"
    PILOT_BRANCH="$(printf '%s\n' "$value" | sed -n '2p')"
}

axeane_install_pilot() {
    if [ -n "$GITHUB_TOKEN" ]; then
        PYTHONPATH="$REPO_ROOT" python3 -m pilot.axeane.git_auth sh "$REPO_ROOT/install.sh" --dev
    else
        sh "$REPO_ROOT/install.sh" --dev
    fi
}

axeane_run_installer_user() {
    local home no_systemd=0
    home="$(getent passwd "$BENCH_USER" | cut -d: -f6)"
    if ! axeane_systemd_booted; then
        no_systemd=1
    fi
    if axeane_systemd_booted; then
        axeane_privileged env AXEANE_SKIP_SYSTEM_PACKAGES=1 AXEANE_PINNED_REPOS=1 \
            PILOT_REPO_URL="$PILOT_REPO_URL" PILOT_BRANCH="$PILOT_BRANCH" \
            BENCH_USER="$BENCH_USER" sh "$REPO_ROOT/install.sh" --dev
    fi
    if [ "$(id -un)" = "$BENCH_USER" ]; then
        (
            export AXEANE_SKIP_SYSTEM_PACKAGES=1 AXEANE_PINNED_REPOS=1
            export AXEANE_NO_SYSTEMD="$no_systemd" PILOT_REPO_URL="$PILOT_REPO_URL"
            export PILOT_BRANCH="$PILOT_BRANCH" AXEANE_GITHUB_TOKEN="$GITHUB_TOKEN"
            export PYTHONPATH="$REPO_ROOT"
            axeane_install_pilot
        )
        return
    fi
    if [ "$(id -u)" -eq 0 ]; then
        AXEANE_GITHUB_TOKEN="$GITHUB_TOKEN" AXEANE_SKIP_SYSTEM_PACKAGES=1 \
            AXEANE_PINNED_REPOS=1 AXEANE_NO_SYSTEMD="$no_systemd" \
            PILOT_REPO_URL="$PILOT_REPO_URL" PILOT_BRANCH="$PILOT_BRANCH" \
            BENCH_USER="$BENCH_USER" PYTHONPATH="$REPO_ROOT" \
            runuser -u "$BENCH_USER" --preserve-environment -- bash -c '
                export HOME="$1"
                if [ -n "$AXEANE_GITHUB_TOKEN" ]; then
                    python3 -m pilot.axeane.git_auth sh "$2" --dev
                else
                    sh "$2" --dev
                fi
            ' _ "$home" "$REPO_ROOT/install.sh"
        return
    fi
    printf '%s\n' "$GITHUB_TOKEN" | sudo -A bash -c '
        IFS= read -r github_token || exit 1
        export AXEANE_GITHUB_TOKEN="$github_token"
        export AXEANE_SKIP_SYSTEM_PACKAGES=1 AXEANE_PINNED_REPOS=1
        export AXEANE_NO_SYSTEMD="$1" PILOT_REPO_URL="$2" PILOT_BRANCH="$3"
        export HOME="$4" PATH="$5" BENCH_USER="$6" PYTHONPATH="$7"
        exec runuser -u "$6" --preserve-environment -- bash -c '\''
            export HOME="$1"
            if [ -n "$AXEANE_GITHUB_TOKEN" ]; then
                python3 -m pilot.axeane.git_auth sh "$2" --dev
            else
                sh "$2" --dev
            fi
        '\'' _ "$4" "$8"
    ' _ "$no_systemd" "$PILOT_REPO_URL" "$PILOT_BRANCH" "$home" "$PATH" \
        "$BENCH_USER" "$REPO_ROOT" "$REPO_ROOT/install.sh"
}

# 5. Install Pilot from its manifest fork, using the installer user pass only.
pilot() {
    local home
    axeane_manifest_fork pilot
    home="$(getent passwd "$BENCH_USER" | cut -d: -f6)"
    axeane_run_installer_user
    if [ -x "$home/pilot/bin/run" ]; then
        :
    else
        axeane_warn "Pilot's run helper is not installed yet; skipping its optional PATH check."
    fi
    if [ -x "$home/pilot/bin/repo" ]; then
        :
    else
        axeane_warn "Pilot's repo helper is not installed yet; skipping its optional PATH check."
    fi
    axeane_warn "MariaDB, Redis, Node, Yarn, and pnpm are installed but no system services were started."
}

axeane_configure_shell_path() {
    local home
    home="$(getent passwd "$BENCH_USER" | cut -d: -f6)"
    axeane_add_line "$home/.profile" 'export PATH="$HOME/pilot/bin:$HOME/.local/bin:/usr/local/bin:$PATH"'
    axeane_add_line "$home/.bashrc" 'export PATH="$HOME/pilot/bin:$HOME/.local/bin:/usr/local/bin:$PATH"'
    axeane_privileged chown "$BENCH_USER:$BENCH_USER" "$home/.profile" "$home/.bashrc"
}

packages
database
redis
node
if ! axeane_systemd_booted; then
    axeane_warn "systemd is not running; installing Pilot without host user-service setup."
fi
axeane_configure_shell_path
pilot
verify
axeane_ok "Azure Linux 4 setup complete for $BENCH_USER."
printf '\nNext steps:\n  su - %s\n  pilot new my-bench\n  pilot start\n' "$BENCH_USER"
