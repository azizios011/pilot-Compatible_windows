from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path


def read_password_file(path: Path) -> str:
    """Read a raw password or DB_PASSWORD assignment without printing it."""
    for line in path.read_text(encoding="utf-8").splitlines():
        value = line.strip()
        if not value or value.startswith("#"):
            continue
        if value.startswith("DB_PASSWORD="):
            _, _, value = value.partition("=")
            value = value.strip()
        if not value or value.upper().startswith(("CHANGE_ME", "REPLACE_ME")):
            raise ValueError(f"{path} does not contain a configured DB_PASSWORD.")
        return value
    raise ValueError(f"{path} does not contain a configured DB_PASSWORD.")


def load_config():
    """Load Pilot's shared database settings and owning server directory."""
    from pilot.config.common import CommonConfig
    from pilot.core.server import Server

    server = Server()
    return server.benches_dir, CommonConfig.read(server.benches_dir)


def connect(config, password: str):
    """Connect to the local MariaDB over TCP using Pilot's configured endpoint."""
    import pymysql

    try:
        return pymysql.connect(
            host=config.mariadb.host,
            port=config.mariadb.port,
            user=config.mariadb.admin_user,
            password=password,
            connect_timeout=10,
            autocommit=True,
            charset="utf8mb4",
        )
    except pymysql.Error as error:
        raise RuntimeError(
            f"Cannot connect to MariaDB at {config.mariadb.host}:{config.mariadb.port}."
        ) from error


def set_root_password(connection, password: str) -> None:
    """Set the root credentials for Pilot's TCP and local database connections."""
    statements = (
        ("CREATE USER IF NOT EXISTS 'root'@'127.0.0.1' IDENTIFIED BY %s", (password,)),
        ("ALTER USER 'root'@'127.0.0.1' IDENTIFIED BY %s", (password,)),
        ("GRANT ALL PRIVILEGES ON *.* TO 'root'@'127.0.0.1' WITH GRANT OPTION", ()),
        ("CREATE USER IF NOT EXISTS 'root'@'localhost' IDENTIFIED BY %s", (password,)),
        ("ALTER USER 'root'@'localhost' IDENTIFIED BY %s", (password,)),
        ("GRANT ALL PRIVILEGES ON *.* TO 'root'@'localhost' WITH GRANT OPTION", ()),
    )
    with connection.cursor() as cursor:
        for statement, values in statements:
            cursor.execute(statement, values)


def save_external_config(benches_dir: Path, config, password: str) -> None:
    """Tell Pilot to use the container-owned MariaDB over loopback TCP."""
    config.mariadb.host = "127.0.0.1"
    config.mariadb.port = 3306
    config.mariadb.admin_user = "root"
    config.mariadb.root_password = password
    config.mariadb.socket_path = ""
    config.mariadb.existing = True
    config.write(benches_dir)


def prepare(password: str) -> None:
    """Configure Pilot and replace MariaDB's initial empty root password."""
    benches_dir, config = load_config()
    benches_dir.mkdir(parents=True, exist_ok=True)
    config.mariadb.host = "127.0.0.1"
    config.mariadb.port = 3306
    config.mariadb.admin_user = "root"
    config.mariadb.root_password = ""
    config.mariadb.socket_path = ""
    config.mariadb.existing = True
    config.write(benches_dir)
    connection = connect(config, "")
    try:
        set_root_password(connection, password)
    finally:
        connection.close()
    save_external_config(benches_dir, config, password)


def rotate(password: str) -> None:
    """Rotate the MariaDB root password and update Pilot's private config."""
    benches_dir, config = load_config()
    try:
        connection = connect(config, config.mariadb.root_password)
    except RuntimeError:
        try:
            connection = connect(config, password)
        except RuntimeError as current_error:
            raise RuntimeError("The configured or mounted MariaDB password was rejected.") from current_error
    try:
        set_root_password(connection, password)
    finally:
        connection.close()
    save_external_config(benches_dir, config, password)


def seal() -> None:
    """Clear the temporary build credential before the image layer is committed."""
    benches_dir, config = load_config()
    connection = connect(config, config.mariadb.root_password)
    try:
        set_root_password(connection, "")
    finally:
        connection.close()
    save_external_config(benches_dir, config, "")


def stop() -> None:
    """Shut down the local MariaDB without exposing its password in argv."""
    _, config = load_config()
    environment = {**os.environ, "MYSQL_PWD": config.mariadb.root_password}
    subprocess.run(
        [
            "mariadb-admin",
            "--protocol=tcp",
            f"--host={config.mariadb.host}",
            f"--port={config.mariadb.port}",
            f"--user={config.mariadb.admin_user}",
            "shutdown",
        ],
        env=environment,
        check=True,
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the private container helper's command line."""
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("prepare", "rotate", "seal", "stop"))
    parser.add_argument("--password-file", type=Path)
    return parser


def main(arguments: list[str] | None = None) -> int:
    """Run one external MariaDB setup operation."""
    args = build_parser().parse_args(arguments)
    try:
        if args.command in ("prepare", "rotate"):
            if args.password_file is None:
                raise ValueError(f"{args.command} requires --password-file.")
            password = read_password_file(args.password_file)
            (prepare if args.command == "prepare" else rotate)(password)
        elif args.command == "seal":
            seal()
        else:
            stop()
    except (OSError, RuntimeError, ValueError) as error:
        print(f"mariadb_config: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
