# Axeane setup

For a public fork, run `curl -fsSL https://raw.githubusercontent.com/azizios011/pilot-Compatible_windows/axeane_kompta/setup.sh | sh`; for a private fork, clone it first and run `./setup.sh` from the checkout.

The script selects `ubuntu` for Ubuntu, Debian, and their derivatives, and `azurelinux4` for Azure Linux 4; use `--setup NAME` or `AXEANE_SETUP=NAME` to select explicitly, and `--check` to verify installed pinned versions without installing packages.

The Ubuntu setup installs pinned MariaDB, Redis, Node.js, npm, Yarn, pnpm, and nvm, then calls `install.sh --dev` for the fork and branch in `pilot/axeane/forks.json`; set `AXEANE_GITHUB_TOKEN` to authenticate a private GitHub clone for this run only, and the token is not persisted.

Ubuntu pins are MariaDB 11.8.6, Redis 8.0.5, Node 26.13.1, npm 12.2.3, Yarn 1.22.22, pnpm 12.21.0, and nvm 0.41.0; Azure Linux 4 pins are Python 3.14.6, MariaDB 11.8.6, Redis 8.0.5, Node 24.19.0, Yarn 1.22.22, and pnpm 11.24.0, with matching `*_VERSION` variables overriding each default.

`BENCH_USER` selects the Pilot account, `AXEANE_USER_UID` can pin its UID in a container, and `AXEANE_USER_PASSWORD` optionally sets its password without placing it in command arguments; `NVM_DIR` applies to Ubuntu, while `PILOT_REPO_URL` and `PILOT_BRANCH` are installer overrides.

`AXEANE_BOOTSTRAP_REPO_URL` and `AXEANE_BOOTSTRAP_BRANCH` override the temporary source checkout used by the curl one-liner; the default is this fork's `axeane_kompta` branch.

The Ubuntu setup links the user's nvm executables into `/usr/local/bin` because Pilot's systemd user services and sandboxed workload units need a stable executable path even when shell profiles are not loaded.

The Azure Linux 4 setup builds its pinned Python, MariaDB, Redis, and Node runtimes under `/opt/custom-runtimes`, exposes stable binaries through `/usr/local/bin`, configures Pilot's DNF package aliases, and installs the manifest Pilot fork in dev mode without starting database or Redis services.

For the Azure Linux 4 container image, see [docker/azurelinux4/README.md](../docker/azurelinux4/README.md); its BuildKit secrets are not copied into the image, and its dev and production-like entrypoints run without systemd.
