from __future__ import annotations

import argparse
import sys
from pathlib import Path


def expose_gunicorn(path: Path, internal_port: int, external_port: int) -> None:
    """Bind a generated Gunicorn service to its container-facing port."""
    content = path.read_text(encoding="utf-8")
    internal = f'bind = "127.0.0.1:{internal_port}"'
    external = f'bind = "0.0.0.0:{external_port}"'
    if internal in content:
        content = content.replace(internal, external)
        path.write_text(content, encoding="utf-8")
    elif external not in content:
        raise ValueError(f"{path} does not contain its expected Gunicorn bind.")


def expose_socketio(path: Path) -> None:
    """Use Frappe's configured TCP port instead of Pilot's nginx-only socket."""
    content = path.read_text(encoding="utf-8")
    lines = content.splitlines(keepends=True)
    matches = [line for line in lines if line.startswith("environment=FRAPPE_SOCKETIO_UDS=")]
    if len(matches) > 1:
        raise ValueError(f"{path} contains multiple Socket.IO UDS settings.")
    if matches:
        content = "".join(line for line in lines if line not in matches)
        path.write_text(content, encoding="utf-8")
    elif "FRAPPE_SOCKETIO_UDS" in content:
        raise ValueError(f"{path} contains an unsupported Socket.IO environment setting.")


def configure(bench_name: str) -> Path:
    """Generate Pilot's supervised production processes for a container."""
    from pilot.core.server import Server
    from pilot.managers.processes.supervisor import SupervisorProcessManager

    bench = Server().bench(bench_name)
    config = bench.config
    config.production.enabled = True
    config.production.process_manager = "supervisor"
    config.production.sandbox = False
    config.lite_mode.enabled = False
    config.admin.enabled = True
    config.admin.domain = config.admin.domain or "localhost"
    config.write(bench.path)

    manager = SupervisorProcessManager(bench)
    manager.write_config()
    expose_gunicorn(manager.bench.config_path / "gunicorn.conf.py", config.http_port, config.http_port)
    expose_gunicorn(
        manager.bench.config_path / "admin-gunicorn.conf.py",
        config.admin.internal_port,
        config.admin.port,
    )
    expose_socketio(manager.supervisor_conf_path)
    return manager.supervisor_conf_path


def main(arguments: list[str] | None = None) -> int:
    """Configure one Pilot bench and print its supervisord config path."""
    parser = argparse.ArgumentParser()
    parser.add_argument("bench")
    args = parser.parse_args(arguments)
    try:
        print(configure(args.bench))
    except (OSError, ValueError, RuntimeError) as error:
        print(f"production_config: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
