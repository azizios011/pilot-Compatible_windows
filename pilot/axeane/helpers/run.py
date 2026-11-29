from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from pilot.axeane.forks import ForkManifest
from pilot.axeane.helpers._common import (
    CommandRunner,
    bench_command,
    default_site,
    load_bench,
    run_command,
    save_default_site,
    selected_bench,
)

Confirm = Callable[[str], bool]


def build_parser() -> argparse.ArgumentParser:
    """Build the short-command interface."""
    parser = argparse.ArgumentParser(prog="run", description="Pilot helper commands.")
    commands = parser.add_subparsers(dest="command", required=True)
    _add_install_commands(commands)
    _add_site_app_commands(commands)
    _add_common_commands(commands)
    _add_admin_commands(commands)
    _add_extra_commands(commands)
    return parser


def _add_install_commands(commands) -> None:
    """Add bench and app creation commands."""
    init = commands.add_parser("init")
    init.add_argument("name")
    init.add_argument("--admin-password")
    init.add_argument("--frappe-branch")
    init.add_argument("--admin-domain")
    init.add_argument("--database", choices=("mariadb", "postgres", "sqlite"))
    init.add_argument("--skip-assets", action="store_true")
    init.add_argument("--skip-frontend", action="store_true")
    init.add_argument("--no-dev", action="store_true")
    init.add_argument("--commit")
    init.add_argument("--country")

    get_app = commands.add_parser("get-app")
    get_app.add_argument("apps", nargs="+")
    get_app.add_argument("--branch")
    get_app.add_argument("--overwrite", action="store_true")
    get_app.add_argument("--skip-assets", action="store_true")

    site = commands.add_parser("site")
    site.add_argument("name")
    site.add_argument("--admin-password")
    site.add_argument("--skip-assets", action="store_true")


def _add_site_app_commands(commands) -> None:
    """Add commands that operate on apps installed in a bench or site."""
    for name in ("install-app", "uninstall-app"):
        app_command = commands.add_parser(name)
        app_command.add_argument("site")
        app_command.add_argument("apps", nargs="+")

    list_apps = commands.add_parser("list-apps")
    list_apps.add_argument("site", nargs="?")


def _add_common_commands(commands) -> None:
    """Add common bench lifecycle and maintenance commands."""
    use = commands.add_parser("use")
    use.add_argument("site")
    update = commands.add_parser("update")
    update.add_argument("--reset", action="store_true")
    update.add_argument("--no-reset", action="store_true")
    update.add_argument("--patch", action="store_true")
    update.add_argument("--no-backup", action="store_true")

    for name in ("start", "stop", "restart", "build", "upgrade"):
        commands.add_parser(name)
    console = commands.add_parser("console")
    console.add_argument("site", nargs="?")
    clean = commands.add_parser("clean")
    clean.add_argument("--hard", action="store_true")
    nuke = commands.add_parser("nuke")
    nuke.add_argument("bench_name", nargs="?")
    nuke.add_argument("--yes", action="store_true")

    for name in ("ls", "unprod", "doctor"):
        commands.add_parser(name)


def _add_admin_commands(commands) -> None:
    """Add Admin and production commands."""
    admin = commands.add_parser("admin")
    admin.add_argument("--set-password", action="store_true")
    admin.add_argument("--password")
    prod = commands.add_parser("prod")
    prod.add_argument("--domain")
    prod.add_argument("--admin-domain")
    prod.add_argument("--tls", action="store_true")
    prod.add_argument("--letsencrypt-email")
    prod.add_argument("--process-manager", choices=("systemd", "supervisord"))


def _add_extra_commands(commands) -> None:
    """Add task, process, and clone commands."""
    tasks = commands.add_parser("tasks")
    tasks.add_argument("action", choices=("status", "start", "stop"), nargs="?", default="status")
    processes = commands.add_parser("processes")
    processes.add_argument("action", choices=("ls", "list", "restart", "disable", "enable"), nargs="?")
    clone_bench = commands.add_parser("clone-bench")
    clone_bench.add_argument("target")
    clone_site = commands.add_parser("clone-site")
    clone_site.add_argument("source")
    clone_site.add_argument("target")


def extract_bench(arguments: Sequence[str]) -> tuple[str | None, list[str]]:
    """Remove a helper-level bench option wherever it appears."""
    bench_name = None
    remaining = []
    skip_next = False
    for argument in arguments:
        if skip_next:
            bench_name = argument
            skip_next = False
        elif argument in ("-b", "--bench"):
            skip_next = True
        elif argument.startswith(("-b=", "--bench=")):
            bench_name = argument.split("=", 1)[1]
        else:
            remaining.append(argument)
    if skip_next or bench_name == "":
        raise ValueError("The -b/--bench option requires a bench name.")
    return bench_name, remaining


def main(
    arguments: Sequence[str] | None = None,
    *,
    runner: CommandRunner | None = None,
    confirm: Confirm | None = None,
    bench_loader: Callable = load_bench,
    manifest: ForkManifest | None = None,
) -> int:
    """Dispatch one helper command."""
    runner = runner or _subprocess_runner
    confirm = confirm or _confirm
    argv = list(sys.argv[1:] if arguments is None else arguments)
    try:
        bench_option, argv = extract_bench(argv)
        args, extra = build_parser().parse_known_args(argv)
        if args.command in {"doctor", "nuke"} and extra:
            raise ValueError(f"Unsupported `run {args.command}` arguments: {' '.join(extra)}")
        return dispatch(args, extra, bench_option, runner, confirm, bench_loader, manifest)
    except ValueError as error:
        print(f"run: {error}", file=sys.stderr)
        return 2


def dispatch(
    args: argparse.Namespace,
    extra: list[str],
    bench_option: str | None,
    runner: CommandRunner,
    confirm: Confirm,
    bench_loader: Callable,
    manifest: ForkManifest | None,
) -> int:
    """Run one parsed helper command."""
    handlers = {
        "ls": lambda: run_listing(extra, runner),
        "doctor": lambda: run_doctor_command(manifest),
        "init": lambda: initialize_bench(args, extra, bench_option, runner, bench_loader, manifest),
        "get-app": lambda: get_apps(args, extra, bench_option, runner, manifest),
        "site": lambda: new_site(args, extra, bench_option, runner),
        "install-app": lambda: site_apps(args, extra, bench_option, runner),
        "uninstall-app": lambda: site_apps(args, extra, bench_option, runner),
        "list-apps": lambda: list_apps(args, extra, bench_option, runner),
        "use": lambda: set_default_site(args, extra, bench_option, runner, bench_loader),
        "update": lambda: update_apps(args, extra, bench_option, runner, bench_loader),
    }
    handler = handlers.get(args.command)
    return handler() if handler else dispatch_remaining(
        args, extra, bench_option, runner, confirm, bench_loader
    )


def run_doctor_command(manifest) -> int:
    """Run host and manifest checks."""
    from pilot.axeane.helpers.doctor import run_doctor

    return run_doctor(manifest)


def run_listing(extra, runner) -> int:
    """List benches through Pilot."""
    run_command(["pilot", "ls", *extra], runner)
    return 0


def initialize_bench(args, extra, bench_option, runner, bench_loader, manifest) -> int:
    """Create and initialize a bench without opening the setup wizard."""
    if bench_option:
        raise ValueError("`run init NAME` creates its target bench; do not pass -b.")
    fork = (manifest or ForkManifest.load()).frappe
    run_command(_new_bench_command(args, fork.branch), runner)
    run_command(_initialize_command(args, extra), runner)
    print(f"Admin URL: {bench_loader(args.name).config.admin_url}")
    return 0


def _new_bench_command(args, default_branch: str) -> list[str]:
    """Build the Pilot command that creates a bench."""
    password = args.admin_password
    if password is None:
        password = os.environ.get("AXEANE_ADMIN_PASSWORD")
    command = ["pilot", "new", args.name, "--frappe-branch", args.frappe_branch or default_branch]
    command.extend(["--database", args.database or "mariadb"])
    if args.admin_domain:
        command.extend(["--admin-domain", args.admin_domain])
    if password is not None:
        command.extend(["--admin-password", password])
    return command


def _initialize_command(args, extra: list[str]) -> list[str]:
    """Build Pilot's non-interactive bench initialization command."""
    initialize = bench_command(args.name, "init")
    if args.no_dev:
        initialize.append("--no-dev")
    if args.commit:
        initialize.extend(["--commit", args.commit])
    if args.country:
        initialize.extend(["--country", args.country])
    if args.skip_assets or args.skip_frontend:
        initialize.append("--skip-frontend")
    return [*initialize, *extra]


def get_apps(args, extra, bench_option, runner, manifest) -> int:
    """Resolve manifest app keys and install each fork from its declared branch."""
    if args.overwrite:
        raise ValueError("Pilot has no safe `get-app --overwrite` equivalent; remove the app explicitly first.")
    selected = selected_bench(bench_option, runner)
    forks = manifest or ForkManifest.load()
    for name in args.apps:
        entry = forks.apps.get(name)
        if entry:
            repo = entry.repo
            branch = args.branch or entry.branch
        elif _is_repository_url(name):
            repo = name
            branch = args.branch
        else:
            raise ValueError(f"Unknown app '{name}'; use a manifest app key or a repository URL.")
        command = bench_command(selected, "get-app", repo)
        if branch:
            command.extend(["--branch", branch])
        if args.skip_assets:
            command.append("--skip-assets")
        run_command([*command, *extra], runner)
    return 0


def new_site(args, extra, bench_option, runner) -> int:
    """Create a site with Pilot's managed database credentials."""
    _reject_legacy_database_options(extra)
    selected = selected_bench(bench_option, runner)
    command = bench_command(selected, "new-site", args.name)
    if args.admin_password:
        command.extend(["--admin-password", args.admin_password])
    if args.skip_assets:
        command.append("--skip-assets")
    run_command([*command, *extra], runner)
    return 0


def site_apps(args, extra, bench_option, runner) -> int:
    """Install or uninstall apps on the named site."""
    selected = selected_bench(bench_option, runner)
    command = bench_command(selected, args.command, args.site, *args.apps)
    run_command([*command, *extra], runner)
    return 0


def list_apps(args, extra, bench_option, runner) -> int:
    """List apps installed in a bench or on one site."""
    selected = selected_bench(bench_option, runner)
    command = ["list-apps"] if not args.site else ["list-site-apps", args.site]
    run_command([*bench_command(selected, *command), *extra], runner)
    return 0


def set_default_site(args, extra, bench_option, runner, bench_loader) -> int:
    """Persist the selected site in user configuration outside bench.toml."""
    if extra:
        raise ValueError(f"Unsupported `run use` arguments: {' '.join(extra)}")
    selected = selected_bench(bench_option, runner)
    bench = bench_loader(selected)
    if args.site not in {site.config.name for site in bench.sites()}:
        raise ValueError(f"Site '{args.site}' does not exist in bench '{selected}'.")
    save_default_site(selected, args.site)
    print(f"Default site for '{selected}' is now '{args.site}'.")
    return 0


def update_apps(args, extra, bench_option, runner, bench_loader) -> int:
    """Start Pilot's safeguarded app-update migration."""
    if args.no_reset:
        raise ValueError("Pilot app updates move to their target revisions; `--no-reset` has no equivalent.")
    if args.patch or args.no_backup or extra:
        raise ValueError("Pilot's update migration does not support --patch, --no-backup, or extra flags.")
    selected = selected_bench(bench_option, runner)
    bench = bench_loader(selected)
    operation = bench.migrations.create_update()
    task_id = operation.begin()
    print(f"Queued Pilot update migration {operation.id} (task {task_id}).")
    return 0


def dispatch_remaining(args, extra, bench_option, runner, confirm, bench_loader) -> int:
    """Dispatch commands that map directly to Pilot's CLI."""
    name = args.command
    if name == "nuke":
        return nuke_bench(args, bench_option, runner, confirm, bench_loader)
    selected = selected_bench(bench_option, runner) if _needs_bench(name) else None
    if name == "clean":
        return clean_bench(args, extra, selected, runner, bench_loader)
    command = remaining_command(args, selected, extra)
    if command:
        run_command(command, runner)
    if name == "admin":
        print(f"Admin URL: {bench_loader(selected).config.admin_url}")
    return 0


def remaining_command(args, selected, extra) -> list[str]:
    """Build the Pilot argv for a command without a special execution path."""
    builders = {
        "console": lambda: bench_command(
            selected, "frappe", "--site", args.site or default_site(selected), "console", *extra
        ),
        "admin": lambda: admin_command(args, selected, extra),
        "prod": lambda: production_command(args, selected, extra),
        "unprod": lambda: bench_command(selected, "remove", "production", *extra),
        "tasks": lambda: bench_command(selected, "tasks", args.action, *extra),
        "processes": lambda: bench_command(selected, "processes", args.action or "ls", *extra),
        "build": lambda: bench_command(selected, "build", "--force", *extra),
        "clone-bench": lambda: bench_command(selected, "clone-bench", args.target, *extra),
        "clone-site": lambda: bench_command(selected, "clone-site", args.source, args.target, *extra),
        "upgrade": lambda: bench_command(selected, "admin", "upgrade", *extra),
    }
    if args.command in builders:
        return builders[args.command]()
    return bench_command(selected, args.command, *extra)


def _needs_bench(command: str) -> bool:
    """Whether a helper command requires a selected bench."""
    return command not in {"ls", "doctor"}


def clean_bench(args, extra, selected, runner, bench_loader) -> int:
    """Clear each site's Frappe caches and optionally remove local cache files."""
    sites = bench_loader(selected).sites()
    for site in sites:
        for frappe_command in ("clear-cache", "clear-website-cache"):
            command = bench_command(selected, "frappe", "--site", site.config.name, frappe_command)
            run_command([*command, *extra], runner)
    if args.hard:
        clean_files(bench_loader(selected).path)
    return 0


def clean_files(bench_path: Path) -> None:
    """Remove only the legacy helper's named generated caches and log files."""
    if bench_path.is_symlink():
        raise ValueError(f"Refusing hard clean through a bench symlink: {bench_path}")
    _remove_pycache_directories(bench_path)
    _remove_bytecode_files(bench_path)
    _remove_node_cache(bench_path)
    _remove_log_files(bench_path)


def _remove_pycache_directories(bench_path: Path) -> None:
    """Remove generated Python cache directories within a bench."""
    for path in bench_path.rglob("__pycache__"):
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)


def _remove_bytecode_files(bench_path: Path) -> None:
    """Remove generated Python bytecode within a bench."""
    for path in bench_path.rglob("*.pyc"):
        if path.is_file() and not path.is_symlink():
            path.unlink()


def _remove_node_cache(bench_path: Path) -> None:
    """Remove the legacy node cache folder within a bench."""
    node_cache = bench_path / "node_modules" / ".cache"
    if node_cache.is_dir() and not node_cache.is_symlink():
        shutil.rmtree(node_cache)


def _remove_log_files(bench_path: Path) -> None:
    """Remove matching log files without following symlinks."""
    logs = bench_path / "logs"
    if logs.is_dir() and not logs.is_symlink():
        for path in logs.glob("*.log*"):
            if path.is_file() and not path.is_symlink():
                path.unlink()


def nuke_bench(args, bench_option, runner, confirm, bench_loader) -> int:
    """Drop each site and then ask Pilot to remove the now-empty bench."""
    selected = args.bench_name or selected_bench(bench_option, runner)
    sites = [site.config.name for site in bench_loader(selected).sites()]
    targets = ", ".join(sites) if sites else "no sites"
    if not args.yes and not confirm(f"Drop {targets} and delete bench '{selected}'?"):
        print("Aborted.")
        return 0
    for site in sites:
        run_command(["pilot", "--yes", "-b", selected, "drop-site", site, "--force"], runner)
    run_command(["pilot", "--yes", "-b", selected, "drop"], runner)
    return 0


def admin_command(args, selected, extra) -> list[str]:
    """Build the Pilot command that changes the Admin password, if requested."""
    if args.password and not args.set_password:
        raise ValueError("Pass --set-password to change the Admin password.")
    if args.set_password:
        command = bench_command(selected, "set-admin-password")
        if args.password:
            command.extend(["--password", args.password])
        command.extend(extra)
    elif extra:
        raise ValueError(f"Unsupported `run admin` arguments: {' '.join(extra)}")
    else:
        command = []
    return command


def production_command(args, selected, extra) -> list[str]:
    """Map the helper's --domain spelling to Pilot's --admin-domain."""
    if args.domain and args.admin_domain:
        raise ValueError("Use either --domain or --admin-domain, not both.")
    command = bench_command(selected, "setup", "production")
    domain = args.domain or args.admin_domain
    if domain:
        command.extend(["--admin-domain", domain])
    if args.tls:
        command.append("--tls")
    if args.letsencrypt_email:
        command.extend(["--letsencrypt-email", args.letsencrypt_email])
    if args.process_manager:
        command.extend(["--process-manager", args.process_manager])
    return [*command, *extra]


def _reject_legacy_database_options(arguments: Sequence[str]) -> None:
    """Reject Bench-only database credential and socket switches."""
    legacy = {
        "--db-socket",
        "--db-root-user",
        "--db-root-password",
        "--mariadb-root-username",
        "--mariadb-root-password",
        "--no-mariadb-socket",
    }
    for argument in arguments:
        flag = argument.split("=", 1)[0]
        if flag in legacy:
            raise ValueError(f"{flag} is not supported; Pilot always uses the bench's own database credentials.")


def _is_repository_url(value: str) -> bool:
    """Whether an app argument is a raw Git URL."""
    return "://" in value or value.startswith("git@")


def _subprocess_runner(command, *, cwd=None, text=True, capture_output=False, check=False):
    """Run a command without invoking a shell."""
    return subprocess.run(command, cwd=cwd, text=text, capture_output=capture_output, check=check)


def _confirm(prompt: str) -> bool:
    """Ask before destructive work."""
    return input(f"{prompt} [y/N]: ").strip().lower() == "y"


if __name__ == "__main__":
    raise SystemExit(main())
