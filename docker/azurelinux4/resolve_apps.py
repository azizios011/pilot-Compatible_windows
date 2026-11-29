from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


def _requested_keys(path: Path | None, apps: dict) -> list[str]:
    if path is None or not path.exists():
        return list(apps)
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        return list(apps)
    requested = re.findall(r"[A-Za-z0-9_-]+", "\n".join(line.split("#", 1)[0] for line in text.splitlines()))
    return list(apps) if requested == ["all"] else requested


def _include_dependencies(
    name: str,
    apps: dict,
    visiting: set[str],
    included: set[str],
    ordered: list[str],
) -> None:
    if name not in apps:
        raise ValueError(f"Unknown Marketplace app key '{name}'.")
    if name in visiting:
        raise ValueError(f"App dependency cycle includes '{name}'.")
    if name in included:
        return
    visiting.add(name)
    for dependency in apps[name].get("dependencies", {}):
        _include_dependencies(dependency, apps, visiting, included, ordered)
    visiting.remove(name)
    included.add(name)
    ordered.append(name)


def requested_apps(path: Path | None, manifest_path: Path) -> list[str]:
    """Resolve app keys and dependencies in manifest order."""
    apps = json.loads(manifest_path.read_text(encoding="utf-8")).get("apps", {})
    requested = _requested_keys(path, apps)
    ordered: list[str] = []
    visiting: set[str] = set()
    included: set[str] = set()
    for name in requested:
        _include_dependencies(name, apps, visiting, included, ordered)
    return ordered


def main(arguments: list[str] | None = None) -> int:
    """Print one validated app key per line for the image bake."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--apps-file", type=Path)
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args(arguments)
    try:
        print("\n".join(requested_apps(args.apps_file, args.manifest)))
    except (OSError, json.JSONDecodeError, ValueError) as error:
        print(f"resolve_apps: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
