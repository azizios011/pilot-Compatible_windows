from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

DOCKER_HELPERS = Path(__file__).resolve().parents[3] / "docker" / "azurelinux4"


def _load_helper(name: str):
    spec = importlib.util.spec_from_file_location(name, DOCKER_HELPERS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mariadb_config = _load_helper("mariadb_config")
read_password_file = mariadb_config.read_password_file
requested_apps = _load_helper("resolve_apps").requested_apps
production_config = _load_helper("production_config")


def test_read_password_file_supports_key_value_and_comments(tmp_path: Path) -> None:
    path = tmp_path / "db_password.txt"
    path.write_text("# container database password\nDB_PASSWORD=secret-value\n")

    assert read_password_file(path) == "secret-value"


def test_read_password_file_supports_raw_passwords_with_equals(tmp_path: Path) -> None:
    path = tmp_path / "db_password.txt"
    path.write_text("raw=password\n")

    assert read_password_file(path) == "raw=password"


@pytest.mark.parametrize("value", ["", "CHANGE_ME", "replace_me_now"])
def test_read_password_file_rejects_empty_or_placeholder_values(tmp_path: Path, value: str) -> None:
    path = tmp_path / "db_password.txt"
    path.write_text(f"DB_PASSWORD={value}\n")

    with pytest.raises(ValueError, match="configured DB_PASSWORD"):
        read_password_file(path)


def test_resolve_apps_includes_dependencies_once_and_in_order(tmp_path: Path) -> None:
    manifest = tmp_path / "forks.json"
    manifest.write_text(
        json.dumps(
            {
                "apps": {
                    "erpnext": {"dependencies": {}},
                    "hrms": {"dependencies": {"erpnext": ">=16"}},
                    "books": {"dependencies": {}},
                }
            }
        )
    )
    apps_file = tmp_path / "bench_apps.txt"
    apps_file.write_text("hrms books\n")

    assert requested_apps(apps_file, manifest) == ["erpnext", "hrms", "books"]


def test_resolve_apps_rejects_non_manifest_keys(tmp_path: Path) -> None:
    manifest = tmp_path / "forks.json"
    manifest.write_text(json.dumps({"apps": {"erpnext": {"dependencies": {}}}}))
    apps_file = tmp_path / "bench_apps.txt"
    apps_file.write_text("frappe\n")

    with pytest.raises(ValueError, match="Unknown Marketplace app"):
        requested_apps(apps_file, manifest)


def test_resolve_apps_rejects_dependency_cycles(tmp_path: Path) -> None:
    manifest = tmp_path / "forks.json"
    manifest.write_text(
        json.dumps(
            {
                "apps": {
                    "first": {"dependencies": {"second": ">=1"}},
                    "second": {"dependencies": {"first": ">=1"}},
                }
            }
        )
    )
    apps_file = tmp_path / "bench_apps.txt"
    apps_file.write_text("first\n")

    with pytest.raises(ValueError, match="dependency cycle"):
        requested_apps(apps_file, manifest)


def test_expose_gunicorn_is_repeatable(tmp_path: Path) -> None:
    config = tmp_path / "gunicorn.conf.py"
    config.write_text('bind = "127.0.0.1:8000"\nworkers = 2\n')

    production_config.expose_gunicorn(config, 8000, 8000)
    production_config.expose_gunicorn(config, 8000, 8000)

    assert config.read_text().startswith('bind = "0.0.0.0:8000"')


def test_expose_socketio_removes_only_the_local_socket_setting(tmp_path: Path) -> None:
    config = tmp_path / "supervisord.conf"
    config.write_text(
        "[program:frappe-bench-socketio]\n"
        'environment=FRAPPE_SOCKETIO_UDS="/home/frappe/pilot/benches/frappe-bench/config/socketio.sock"\n'
        "autostart=true\n"
    )

    production_config.expose_socketio(config)
    production_config.expose_socketio(config)

    assert "FRAPPE_SOCKETIO_UDS" not in config.read_text()
    assert "autostart=true" in config.read_text()


def test_set_root_password_updates_both_local_mariadb_accounts() -> None:
    class Cursor:
        def __init__(self) -> None:
            self.calls = []

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            return None

        def execute(self, statement, values) -> None:
            self.calls.append((statement, values))

    class Connection:
        def __init__(self) -> None:
            self.cursor_instance = Cursor()

        def cursor(self):
            return self.cursor_instance

    connection = Connection()
    mariadb_config.set_root_password(connection, "")

    calls = connection.cursor_instance.calls
    assert len(calls) == 6
    assert calls[1] == ("ALTER USER 'root'@'127.0.0.1' IDENTIFIED BY %s", ("",))
    assert calls[4] == ("ALTER USER 'root'@'localhost' IDENTIFIED BY %s", ("",))
