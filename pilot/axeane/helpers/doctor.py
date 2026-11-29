from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
from pathlib import Path

from pilot.axeane.forks import ForkManifest
from pilot.axeane.helpers._common import manifest_entries


def run_doctor(manifest: ForkManifest | None = None) -> int:
    """Check Pilot, Node, configured tool pins, forks, and the next bench ports."""
    failures = 0
    failures += check_pilot()
    failures += check_node()
    failures += check_pinned_tools()
    failures += check_forks(manifest or ForkManifest.load())
    failures += check_bench_ports()
    if failures:
        print(f"Doctor found {failures} problem(s).")
        return 1
    print("Doctor checks passed.")
    return 0


def check_pilot() -> int:
    """Check the Pilot launcher is discoverable in PATH."""
    executable = shutil.which("pilot")
    if not executable:
        return _failure("pilot is not on PATH.")
    print(f"[+] pilot is on PATH: {executable}")
    return 0


def check_node() -> int:
    """Check the installed Node.js major version."""
    result = _version_command(["node", "--version"])
    match = re.fullmatch(r"v(\d+)\.\d+\.\d+", result or "")
    if match and int(match.group(1)) >= 24:
        print(f"[+] Node {result}")
        return 0
    return _failure(f"Node >=24 is required; found {result or 'missing'}.")


def check_pinned_tools() -> int:
    """Compare MariaDB and Redis with setup pins when the setup file is available."""
    common = Path(__file__).resolve().parents[3] / "setups" / "common.sh"
    if not common.is_file():
        print("[!] setups/common.sh is absent; skipping MariaDB and Redis pin checks.")
        return 0
    pins = _read_pins(common)
    failures = 0
    failures += _check_contains("MariaDB", pins["MARIADB_VERSION"], ["mariadb", "--version"])
    failures += _check_contains("Redis", pins["REDIS_VERSION"], ["redis-server", "--version"])
    return failures


def _read_pins(path: Path) -> dict[str, str]:
    """Read version defaults without sourcing a shell script."""
    content = path.read_text(encoding="utf-8")
    pins = {}
    for name in ("MARIADB_VERSION", "REDIS_VERSION"):
        match = re.search(rf'{name}="\$\{{{name}:-([^}}]+)\}}"', content)
        if not match:
            raise ValueError(f"Could not read {name} from {path}.")
        pins[name] = os.environ.get(name, match.group(1))
    return pins


def check_forks(manifest: ForkManifest) -> int:
    """Check every manifest branch is reachable from its declared repository."""
    failures = 0
    for name, repo, branch in manifest_entries(manifest):
        command = ["git", "ls-remote", "--exit-code", "--heads", repo, branch]
        print(f"$ {' '.join(command)}")
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=15, check=False)
        except (OSError, subprocess.TimeoutExpired) as error:
            failures += _failure(f"{name}: git ls-remote failed: {error}")
            continue
        if result.returncode or not result.stdout.strip():
            failures += _failure(f"{name}: branch '{branch}' is not reachable at {repo}.")
        else:
            print(f"[+] {name}: {branch}")
    return failures


def check_bench_ports() -> int:
    """Check Pilot can allocate a free port set for another bench."""
    from pilot.config import BenchConfig
    from pilot.core.server import Server

    defaults = BenchConfig.default_ports()
    bases = [*defaults.values(), defaults["admin.port"] + 1]
    owners = {}
    failures = 0
    for bench_path in Server().bench_paths:
        config = BenchConfig.read(bench_path / "bench.toml")
        for port in _configured_ports(config):
            if port in owners:
                failures += _failure(f"Bench port {port} is assigned to both {owners[port]} and {bench_path.name}.")
            owners[port] = bench_path.name
    offset = _free_port_offset(bases, set(owners))
    if offset is None:
        return failures + _failure("No free bench port set was found.")
    candidates = sorted(port + offset for port in bases)
    print(f"[+] Bench ports are available at offset {offset}: {', '.join(map(str, candidates))}")
    return failures


def _configured_ports(config) -> set[int]:
    """Return all ports reserved by one bench config."""
    return {
        config.http_port,
        config.socketio_port,
        config.redis.cache_port,
        config.redis.queue_port,
        config.admin.port,
        config.admin.port + 1,
    }


def _free_port_offset(bases: list[int], used: set[int]) -> int | None:
    """Return Pilot's first available bench port offset, if any."""
    offset_limit = min(1024, 65536 - max(bases) + 1)
    for offset in range(offset_limit):
        candidates = {port + offset for port in bases}
        if candidates.isdisjoint(used) and all(not _port_is_live(port) for port in candidates):
            return offset
    return None


def _port_is_live(port: int) -> bool:
    """Whether a process accepts TCP connections on localhost at this port."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.05):
            return True
    except OSError:
        return False


def _version_command(command: list[str]) -> str:
    """Run a version command and return its stdout, or an empty string if unavailable."""
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def _check_contains(name: str, expected: str, command: list[str]) -> int:
    """Check an installed version string contains the required version token."""
    actual = _version_command(command)
    marker = f"{expected}-MariaDB" if name == "MariaDB" else f"v={expected} "
    if marker in actual:
        print(f"[+] {name} {expected}")
        return 0
    return _failure(f"{name} must be {expected}; found {actual or 'missing'}.")


def _failure(message: str) -> int:
    """Report one failed check."""
    print(f"[x] {message}")
    return 1
