#!/usr/bin/env bash
set -euo pipefail

IMAGE="${1:-ubuntu:24.04}"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK_DIR="$(mktemp -d)"
trap 'rm -rf "$WORK_DIR"' EXIT

mkdir "$WORK_DIR/src"
tar -C "$REPO_ROOT" --exclude .git --exclude node_modules --exclude .admin-venv \
    -cf - . | tar -C "$WORK_DIR/src" -xf -
git -C "$WORK_DIR/src" init --quiet --initial-branch axeane_kompta
git -C "$WORK_DIR/src" add --all
git -C "$WORK_DIR/src" -c user.email=smoke@test -c user.name=smoke \
    commit --quiet --message "smoke test snapshot"

echo "=== smoke setup: $IMAGE ==="
docker run --rm -i -v "$WORK_DIR/src:/pilot-src:ro" "$IMAGE" bash -s <<'CONTAINER' | tee "$WORK_DIR/log"
set -euo pipefail
git config --system safe.directory /pilot-src
export AXEANE_SETUP=ubuntu
export PILOT_REPO_URL=file:///pilot-src
export PILOT_BRANCH=axeane_kompta
bash /pilot-src/setup.sh

test -x /home/frappe/pilot/bin/pilot
test -f /home/frappe/pilot/.admin-venv/bin/python
test -L /usr/local/bin/node
runuser -u frappe --preserve-environment -- env HOME=/home/frappe PATH="/usr/local/bin:/usr/bin:/bin" \
    bash -c 'command -v pilot && command -v node && command -v yarn && command -v pnpm'
echo "--- OK ---"
CONTAINER

grep -q -- "--- OK ---" "$WORK_DIR/log"
echo "=== $IMAGE passed ==="
