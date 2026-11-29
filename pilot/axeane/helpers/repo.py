from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from pilot.axeane.forks import ForkManifest
from pilot.axeane.helpers._common import CommandRunner, manifest_entries, run_command


def main(
    arguments: list[str] | None = None,
    *,
    runner: CommandRunner | None = None,
    manifest: ForkManifest | None = None,
    current_directory: Path | None = None,
) -> int:
    """Run the manifest-backed repository helper."""
    runner = runner or _subprocess_runner
    current_directory = current_directory or Path.cwd()
    argv = list(sys.argv[1:] if arguments is None else arguments)
    try:
        if argv and argv[0] in {"ls", "pull", "status"}:
            return _run_subcommand(argv, runner, manifest, current_directory)
        parser = argparse.ArgumentParser(prog="repo", description="Manage manifest fork checkouts.")
        parser.add_argument("key")
        args = parser.parse_args(argv)
        return setup_repositories(args.key, runner, manifest, current_directory)
    except ValueError as error:
        print(f"repo: {error}", file=sys.stderr)
        return 2


def _run_subcommand(argv, runner, manifest, current_directory) -> int:
    """Dispatch listing, pulling, and status commands."""
    parser = argparse.ArgumentParser(prog=f"repo {argv[0]}")
    parser.add_argument("key", nargs="?", default="all")
    args = parser.parse_args(argv[1:])
    entries = _entry_map(manifest)
    keys = _selected_keys(args.key, entries)
    if argv[0] == "ls":
        list_repositories(entries, current_directory)
    elif argv[0] == "pull":
        pull_repositories(keys, entries, runner, current_directory)
    else:
        show_status(keys, entries, runner, current_directory)
    return 0


def setup_repositories(key: str, runner, manifest, current_directory: Path) -> int:
    """Clone missing repositories and check out their manifest branches."""
    entries = _entry_map(manifest)
    for selected in _selected_keys(key, entries):
        repo, branch, directory = entries[selected]
        target = current_directory / directory
        if not target.exists():
            run_command(["git", "clone", "--depth=1", repo, directory], runner, cwd=current_directory)
        elif not target.is_dir():
            raise ValueError(f"Repository target is not a directory: {target}")
        run_command(
            ["git", "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*"],
            runner,
            cwd=target,
        )
        run_command(["git", "fetch", "origin"], runner, cwd=target)
        run_command(["git", "checkout", branch], runner, cwd=target)
    return 0


def list_repositories(entries, current_directory: Path) -> None:
    """Print manifest repo keys, URLs, branches, and local checkout state."""
    print("KEY\tURL\tBRANCH\tCLONED HERE")
    for key, (repo, branch, directory) in entries.items():
        cloned = (current_directory / directory / ".git").exists()
        print(f"{key}\t{repo}\t{branch}\t{'yes' if cloned else 'no'}")


def pull_repositories(keys, entries, runner, current_directory: Path) -> None:
    """Fetch and fast-forward the current branch without resetting local work."""
    for key in keys:
        target = current_directory / entries[key][2]
        if not (target / ".git").exists():
            raise ValueError(f"Repository '{key}' is not cloned here: {target}")
        branch = _current_branch(target, runner)
        dirty = _git_output(["git", "status", "--porcelain"], target, runner)
        if dirty:
            raise ValueError(f"Repository '{key}' has local changes; commit or stash them before pulling.")
        run_command(["git", "fetch", "origin"], runner, cwd=target)
        run_command(["git", "merge", "--ff-only", f"origin/{branch}"], runner, cwd=target)


def show_status(keys, entries, runner, current_directory: Path) -> None:
    """Show the current branch, its divergence from origin, and worktree state."""
    for key in keys:
        target = current_directory / entries[key][2]
        if not (target / ".git").exists():
            print(f"{key}: not cloned here")
            continue
        branch = _current_branch(target, runner)
        upstream = f"origin/{branch}"
        counts = _git_output(["git", "rev-list", "--left-right", "--count", f"HEAD...{upstream}"], target, runner)
        ahead, behind = counts.split()
        dirty = bool(_git_output(["git", "status", "--porcelain"], target, runner))
        print(f"{key}: branch={branch} ahead={ahead} behind={behind} {'dirty' if dirty else 'clean'}")


def _entry_map(manifest: ForkManifest | None) -> dict[str, tuple[str, str, str]]:
    """Map each manifest key to URL, branch, and directory name."""
    entries = manifest_entries(manifest)
    return {
        key: (repo, branch, _directory_name(repo))
        for key, repo, branch in entries
    }


def _directory_name(repository: str) -> str:
    """Use the manifest URL's final path component as its checkout directory."""
    name = Path(urlsplit(repository).path).name
    return name[:-4] if name.endswith(".git") else name


def _selected_keys(key: str, entries: dict) -> list[str]:
    """Resolve a manifest key or all entries, preserving manifest order."""
    if key == "all":
        return list(entries)
    if key not in entries:
        raise ValueError(f"Unknown repository key '{key}'. Choose one of: {', '.join(entries)}.")
    return [key]


def _current_branch(target: Path, runner) -> str:
    """Read the checked-out branch or fail for a detached HEAD."""
    branch = _git_output(["git", "branch", "--show-current"], target, runner)
    if not branch:
        raise ValueError(f"Repository at {target} has a detached HEAD.")
    return branch


def _git_output(command, cwd: Path, runner) -> str:
    """Capture one Git query and raise its exit status on failure."""
    return run_command(command, runner, cwd=cwd, capture_output=True).stdout.strip()


def _subprocess_runner(command, *, cwd=None, text=True, capture_output=False, check=False):
    """Run Git without a shell."""
    return subprocess.run(command, cwd=cwd, text=text, capture_output=capture_output, check=check)


if __name__ == "__main__":
    raise SystemExit(main())
