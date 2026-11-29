"""Tests for the fork manifest loader: the real manifest, the lookup API, and
the failures a malformed manifest must raise."""

import json
from pathlib import Path

import pytest

from pilot.axeane.forks import ForkEntry, ForkManifest, ForkManifestError


def test_load_returns_the_real_manifest():
    manifest = ForkManifest.load()
    assert manifest.owner == "azizios011"
    assert manifest.default_branch == "axeane_kompta"
    assert manifest.frappe.repo == "https://github.com/azizios011/frappe-Compatible_windows.git"
    assert manifest.frappe.branch == "axeane_kompta"


# axeane: the manifest, not the upstream registry, defines the installable app set.
def test_real_manifest_lists_the_known_forks():
    manifest = ForkManifest.load()
    assert set(manifest.apps) == {
        "erpnext",
        "hrms",
        "print_designer",
        "webshop",
        "payments",
        "builder",
        "crm",
        "drive",
        "books",
        "genoffice",
    }
    assert set(manifest.tools) == {"bench", "pilot"}


def test_every_known_repo_and_branch_is_populated():
    manifest = ForkManifest.load()
    entries = [manifest.frappe, *manifest.apps.values(), *manifest.tools.values()]
    for entry in entries:
        assert entry.repo.startswith("https://github.com/azizios011/")
        assert entry.branch
        assert entry.frappe_core


def test_hrms_depends_on_erpnext():
    manifest = ForkManifest.load()
    assert manifest.apps["hrms"].dependencies == {"erpnext": ">=17.0.0-dev,<18.0.0"}


def test_bench_tool_uses_its_own_branch():
    manifest = ForkManifest.load()
    assert manifest.tools["bench"].branch == "bench-6.1.0"


def test_repo_url_looks_up_apps_and_tools():
    manifest = ForkManifest.load()
    assert manifest.repo_url("erpnext") == manifest.apps["erpnext"].repo
    assert manifest.repo_url("bench") == manifest.tools["bench"].repo
    assert manifest.repo_url("frappe") == manifest.frappe.repo


def test_repo_url_raises_for_an_unknown_name():
    manifest = ForkManifest.load()
    with pytest.raises(KeyError, match="No fork named 'missing'"):
        manifest.repo_url("missing")


def test_is_tool_separates_tools_from_apps():
    manifest = ForkManifest.load()
    assert manifest.is_tool("bench") is True
    assert manifest.is_tool("pilot") is True
    assert manifest.is_tool("erpnext") is False
    assert manifest.is_tool("frappe") is False


# axeane: detect fork URLs even when the caller omits .git.
def test_is_fork_repo_matches_manifest_urls():
    manifest = ForkManifest.load()
    assert manifest.is_fork_repo(manifest.frappe.repo)
    assert manifest.is_fork_repo(manifest.apps["erpnext"].repo)
    assert manifest.is_fork_repo(manifest.tools["bench"].repo)
    assert not manifest.is_fork_repo("https://github.com/frappe/frappe.git")
    assert manifest.is_fork_repo(manifest.apps["erpnext"].repo.removesuffix(".git"))


def _manifest_data() -> dict:
    return {
        "owner": "acme",
        "default_branch": "main",
        "frappe": {"repo": "https://github.com/acme/frappe.git"},
        "apps": {"erpnext": {"repo": "https://github.com/acme/erpnext.git"}},
        "tools": {"bench": {"repo": "https://github.com/acme/bench.git"}},
    }


def test_read_builds_entries_and_defaults_the_branch(tmp_path: Path):
    path = tmp_path / "forks.json"
    path.write_text(json.dumps(_manifest_data()), encoding="utf-8")

    manifest = ForkManifest.read(path)
    assert manifest.owner == "acme"
    assert manifest.frappe.branch == "main"
    assert manifest.apps["erpnext"].branch == "main"
    assert manifest.apps["erpnext"].category == "Applications"
    assert manifest.tools["bench"].category == "Tools"


def test_read_rejects_a_malformed_file(tmp_path: Path):
    path = tmp_path / "forks.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ForkManifestError, match="Cannot read the fork manifest"):
        ForkManifest.read(path)


@pytest.mark.parametrize("missing", ["owner", "default_branch", "frappe"])
def test_read_rejects_a_missing_required_key(tmp_path: Path, missing: str):
    path = tmp_path / "forks.json"
    data = _manifest_data()
    data.pop(missing)
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ForkManifestError, match=f"'{missing}'"):
        ForkManifest.read(path)


def test_read_rejects_an_entry_without_a_repo(tmp_path: Path):
    path = tmp_path / "forks.json"
    data = _manifest_data()
    data["apps"]["erpnext"] = {}
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ForkManifestError, match="'erpnext' is missing its repo"):
        ForkManifest.read(path)


def test_from_data_defaults_the_entry_metadata():
    manifest = ForkManifest.from_data(_manifest_data())
    assert isinstance(manifest.apps["erpnext"], ForkEntry)
    assert manifest.apps["erpnext"].title == "erpnext"
    assert manifest.apps["erpnext"].frappe_core == ">=16.0.0"
    assert manifest.apps["erpnext"].dependencies == {}
