# Pilot on Azure Linux 4

This directory builds a Pilot image on Azure Linux 4, installs runtimes from the pinned source versions in `setups/common.sh`, and bakes a bench plus site from the forks in `pilot/axeane/forks.json`. The build requires Docker BuildKit and does not start host services.

Copy the safe templates in `secrets/` to `.txt` files in the same directory. Set `DB_PASSWORD` and `ADMIN_PASSWORD` to non-placeholder values. `gh_token.txt` is optional for public forks; for private forks, set `AXEANE_GITHUB_TOKEN` or `BENCH_GH_TOKEN`. `bench_apps.txt` defaults to `all`; otherwise list manifest app keys separated by spaces or newlines. `site_name.txt` defaults to `dev.local`. Do not commit the `.txt` files.

Build and start the development service with:

```sh
docker compose -f docker/azurelinux4/docker-compose.yml up --build -d pilot-dev
```

The development entrypoint starts the baked MariaDB, rotates its temporary build credential to the mounted database secret, and runs Pilot's development process manager. It exposes the Frappe web, Socket.IO, and Admin ports on 8000, 9000, and 7000. The web and Socket.IO ports use small TCP proxies because Pilot's development processes bind to loopback.

Start the production-like service separately with:

```sh
docker compose -f docker/azurelinux4/docker-compose.yml --profile prod up --build -d pilot-prod
```

This mode uses Pilot's Supervisor process definitions and binds Gunicorn, Socket.IO, and Admin directly to the container ports. It runs without systemd or nginx; TLS termination, static-file caching, and nginx's same-origin Admin embedding are not provided.

Set `INSTALL_DSH=1` to add DeepSeek Harness, or `INSTALL_LIBREOFFICE=1` to install the upstream LibreOffice RPM bundle. `LIBREOFFICE_VERSION` may select a specific release; empty selects the latest stable version. LibreOffice currently supports x86_64 in this image.

The image uses named volumes for the bench configuration and MariaDB data. The build-time DB secret is used only while baking the site; the root account is reset to a blank local-only password and Pilot's shared config is cleared before the image layer is committed. At container startup, the mounted DB secret is applied before Pilot starts. Keep the matching volumes when recreating the same site, and use fresh volumes when changing its identity.

The Azure Linux 4 setup is also available outside Docker with `./setup.sh --setup azurelinux4`. That installs the pinned runtimes and Pilot but intentionally does not start MariaDB, Redis, or Supervisor services.
