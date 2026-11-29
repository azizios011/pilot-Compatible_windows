from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from urllib.parse import quote

from pilot.axeane.forks import ForkManifest

Command = Sequence[str]
CommandRunner = Callable[..., subprocess.CompletedProcess[str]]


def run_command(
    command: Command,
    runner: CommandRunner,
    *,
    cwd: Path | None = None,
    capture_output: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Print and run one command, raising its exit status on failure."""
    command = list(command)
    print(f"\n$ {shlex.join(_redact(command))}")
    result = runner(command, cwd=cwd, text=True, capture_output=capture_output, check=False)
    if capture_output and result.stdout:
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
    if result.returncode:
        if result.stderr:
            print(result.stderr, end="" if result.stderr.endswith("\n") else "\n")
        raise SystemExit(result.returncode)
    return result


def _redact(command: list[str]) -> list[str]:
    """Hide values passed through password flags in the command display."""
    secret_flags = {"--admin-password", "--password"}
    redacted = []
    hide_next = False
    for argument in command:
        if hide_next:
            redacted.append("<redacted>")
            hide_next = False
        elif argument in secret_flags:
            redacted.append(argument)
            hide_next = True
        elif any(argument.startswith(f"{flag}=") for flag in secret_flags):
            redacted.append(argument.split("=", 1)[0] + "=<redacted>")
        else:
            redacted.append(argument)
    return redacted


def selected_bench(explicit: str | None, runner: CommandRunner) -> str:
    """Select a bench from the option, environment, or the sole Pilot listing."""
    if explicit:
        return explicit
    if environment_bench := os.environ.get("AXEANE_BENCH"):
        return environment_bench
    result = run_command(["pilot", "ls"], runner, capture_output=True)
    names = parse_bench_names(result.stdout)
    if len(names) == 1:
        return names[0]
    if not names:
        raise ValueError("No bench was listed by `pilot ls`; pass -b NAME or set AXEANE_BENCH.")
    raise ValueError(f"Several benches were listed ({', '.join(names)}); pass -b NAME.")


def parse_bench_names(output: str) -> list[str]:
    """Read bench names from Pilot's human-readable table."""
    clean = re.sub(r"\x1b\[[0-9;]*m", "", output)
    names = []
    for line in clean.splitlines():
        columns = line.split()
        if len(columns) >= 3 and columns[2] in {"development", "production", "unknown"}:
            names.append(columns[1])
    return names


def load_bench(name: str):
    """Load a Pilot bench through its public Server API."""
    from pilot.core.server import Server

    return Server().bench(name)


def state_file(bench_name: str) -> Path:
    """The per-bench helper state, stored outside bench.toml."""
    config_root = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return config_root / "pilot" / "axeane" / "benches" / f"{quote(bench_name, safe='')}.json"


def save_default_site(bench_name: str, site_name: str) -> None:
    """Save a selected site for helper commands that accept no site argument."""
    path = state_file(bench_name)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"default_site": site_name}) + "\n", encoding="utf-8")
    temporary.replace(path)


def default_site(bench_name: str) -> str:
    """Return a bench's selected site, failing clearly if none was chosen."""
    path = state_file(bench_name)
    try:
        site = json.loads(path.read_text(encoding="utf-8")).get("default_site")
    except FileNotFoundError:
        site = None
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Cannot read helper state at {path}: {error}") from error
    if not site:
        raise ValueError(f"No site selected for '{bench_name}'; use `run use SITE` first.")
    return str(site)


def bench_command(bench_name: str, *arguments: str) -> list[str]:
    """Build a bench-scoped Pilot command."""
    return ["pilot", "-b", bench_name, *arguments]


def manifest_entries(manifest: ForkManifest | None = None) -> list[tuple[str, str, str]]:
    """Return repo helper entries in manifest order as key, URL, branch."""
    manifest = manifest or ForkManifest.load()
    entries = [("frappe", manifest.frappe.repo, manifest.frappe.branch)]
    entries.extend((name, entry.repo, entry.branch) for name, entry in manifest.apps.items())
    entries.extend((name, entry.repo, entry.branch) for name, entry in manifest.tools.items())
    return entries
