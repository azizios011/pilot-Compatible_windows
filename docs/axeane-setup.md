# Axeane setup

For a public fork, run `curl -fsSL https://raw.githubusercontent.com/azizios011/pilot-Compatible_windows/axeane_kompta/setup.sh | sh`; for a private fork, clone it first and run `./setup.sh` from the checkout.

The script selects `ubuntu` for Ubuntu, Debian, and their derivatives, and `azurelinux4` for Azure Linux 4; use `--setup NAME` or `AXEANE_SETUP=NAME` to select explicitly, and `--check` to verify installed pinned versions without installing packages.

The Ubuntu setup installs pinned MariaDB, Redis, Node.js, npm, Yarn, pnpm, and nvm, then calls `install.sh --dev` for the fork and branch in `pilot/axeane/forks.json`; set `AXEANE_GITHUB_TOKEN` to authenticate a private GitHub clone for this run only, and the token is not persisted.

The pinned defaults are MariaDB 11.8.6, Redis 8.0.5, Node 26.13.1, npm 12.2.3, Yarn 1.22.22, pnpm 12.21.0, and nvm 0.41.0; the matching `*_VERSION` variables override them, `BENCH_USER` selects the user in a root container setup, `NVM_DIR` selects nvm's home, and `PILOT_REPO_URL`/`PILOT_BRANCH` override the manifest for testing.

`AXEANE_BOOTSTRAP_REPO_URL` and `AXEANE_BOOTSTRAP_BRANCH` override the temporary source checkout used by the curl one-liner; the default is this fork's `axeane_kompta` branch.

The setup links the user's nvm executables into `/usr/local/bin` because Pilot's systemd user services and sandboxed workload units need a stable executable path even when shell profiles are not loaded.

Azure Linux 4 is deliberately an empty stub and exits with a clear error; to implement it later, fill the numbered package, database, Redis, Node, and Pilot sections in `setups/azurelinux4.sh` without routing unsupported distributions through `install.sh`'s apt fallback.
