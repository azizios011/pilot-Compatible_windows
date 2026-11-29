#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="${AXEANE_REPO_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
. "$REPO_ROOT/setups/common.sh"

packages() {
    # 1. Packages
    :
}

database() {
    # 2. Database
    :
}

redis() {
    # 3. Redis
    :
}

node() {
    # 4. Node
    :
}

pilot() {
    # 5. Pilot
    :
}

printf '%s\n' "Azure Linux 4 setup is not implemented yet. Use the ubuntu setup or fill setups/azurelinux4.sh" >&2
exit 1
