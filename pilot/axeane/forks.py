"""Fork manifest loader for azizios011's Axeane Kompta forks."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


class ForkManifestError(ValueError):
    """The fork manifest is missing or malformed."""


@dataclass(frozen=True)
class ForkEntry:
    """One fork entry: repo, branch, and Marketplace metadata."""

    name: str
    repo: str
    branch: str
    title: str = ""
    description: str = ""
    category: str = ""
    frappe_core: str = ">=16.0.0"
    dependencies: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ForkManifest:
    """The single source of truth for azizios011's forks."""

    owner: str
    default_branch: str
    frappe: ForkEntry
    apps: dict[str, ForkEntry]
    tools: dict[str, ForkEntry]

    @classmethod
    def load(cls) -> "ForkManifest":
        """Load the manifest from forks.json next to this module."""
        return cls.read(Path(__file__).resolve().parent / "forks.json")

    @classmethod
    def read(cls, path: Path) -> "ForkManifest":
        """Read and validate a manifest file."""
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ForkManifestError(f"Cannot read the fork manifest at {path}: {error}") from error
        return cls.from_data(data)

    @classmethod
    def from_data(cls, data: dict) -> "ForkManifest":
        """Build a manifest from its JSON payload, rejecting missing required keys."""
        for key in ("owner", "default_branch", "frappe"):
            if not data.get(key):
                raise ForkManifestError(f"The fork manifest is missing required key '{key}'.")
        default_branch = data["default_branch"]

        def entry(key: str, item: dict, is_tool: bool = False) -> ForkEntry:
            if not item.get("repo"):
                raise ForkManifestError(f"The fork entry '{key}' is missing its repo URL.")
            return ForkEntry(
                name=key,
                repo=item["repo"],
                branch=item.get("branch") or default_branch,
                title=item.get("title") or key,
                description=item.get("description", ""),
                category=item.get("category", "Tools" if is_tool else "Applications"),
                frappe_core=item.get("frappe_core", ">=16.0.0"),
                dependencies=item.get("dependencies", {}),
            )

        frappe_entry = entry("frappe", data["frappe"])
        apps = {key: entry(key, item) for key, item in data.get("apps", {}).items()}
        tools = {key: entry(key, item, is_tool=True) for key, item in data.get("tools", {}).items()}
        return cls(
            owner=data["owner"],
            default_branch=default_branch,
            frappe=frappe_entry,
            apps=apps,
            tools=tools,
        )

    def repo_url(self, name: str) -> str:
        """The repo URL for a framework app, app, or tool by name."""
        entry = self.frappe if name == "frappe" else self.apps.get(name) or self.tools.get(name)
        if entry is None:
            raise KeyError(f"No fork named '{name}' in manifest.")
        return entry.repo

    def is_fork_repo(self, repo_url: str) -> bool:
        """Whether a repo URL is declared in this manifest."""
        normalized = repo_url.lower().removesuffix(".git").rstrip("/")
        return normalized in {
            entry.lower().removesuffix(".git").rstrip("/")
            for entry in (
                self.frappe.repo,
                *(item.repo for item in self.apps.values()),
                *(item.repo for item in self.tools.values()),
            )
        }

    def is_tool(self, name: str) -> bool:
        """Whether a fork is a tool (never shown in the Marketplace)."""
        return name in self.tools
