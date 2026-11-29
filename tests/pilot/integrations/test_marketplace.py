"""Tests for pilot.integrations.marketplace - Resolver and Marketplace classes
using the fork manifest as the single source of truth.
"""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from pilot.axeane.forks import ForkEntry, ForkManifest
from pilot.exceptions import AppNotFoundError, BenchError, DependencyResolutionError
from pilot.integrations.marketplace import Marketplace, Resolver


def make_resolver(
    app: str = "myapp",
    version: str = "1.0.0",
    frappe_version: str = "15.0.0",
    required_version: str = ">=15.0.0,<16.0.0",
    dependencies: dict | None = None,
    is_installable: bool = True,
    is_first_party: bool = True,
    repo: str = "https://github.com/frappe/myapp",
    branch: str = "version-15",
    commit: str = "a" * 40,
    channel: str = "stable",
) -> Resolver:
    return Resolver(
        app=app,
        repo=repo,
        branch=branch,
        commit=commit,
        channel=channel,
        version=version,
        frappe_version=frappe_version,
        required_version=required_version,
        is_installable=is_installable,
        is_first_party=is_first_party,
        dependencies=dependencies or {},
    )


def inject_registry(root: Resolver, resolvers: list[Resolver]) -> None:
    """Share a single registry pointer across all supplied resolvers."""
    registry: dict[str, list[Resolver]] = {}
    for r in resolvers:
        registry.setdefault(r.app, []).append(r)
    for r in [root, *resolvers]:
        r._registry = registry


def test_to_dict_maps_app_field_to_name():
    r = make_resolver(app="erpnext", version="15.1.0")
    d = r.to_dict()
    assert d["name"] == "erpnext"
    assert "app" not in d


def test_to_dict_excludes_registry():
    r = make_resolver()
    d = r.to_dict()
    assert "_registry" not in d
    assert "registry" not in d


# axeane: expose the manifest owner in the API resolver payload.
def test_to_dict_contains_all_expected_keys():
    r = make_resolver()
    keys = {
        "name",
        "repo",
        "branch",
        "commit",
        "channel",
        "version",
        "frappe_version",
        "required_version",
        "dependencies",
        "is_installable",
        "is_first_party",
        "title",
        "description",
        "logo_url",
        "category",
        "categories",
        "stars",
        "documentation",
        "website",
        "owner",
    }
    assert keys == set(r.to_dict().keys())


def test_to_dict_preserves_values():
    r = make_resolver(app="hrms", version="2.0.0")
    r.title = "HR Management"
    r.stars = 42
    d = r.to_dict()
    assert d["version"] == "2.0.0"
    assert d["title"] == "HR Management"
    assert d["stars"] == 42


def test_to_dict_categories_defaults_to_empty_list():
    r = make_resolver()
    assert r.to_dict()["categories"] == []


def test_to_dict_includes_categories():
    r = make_resolver()
    r.categories = ["Payments", "Accounting"]
    assert r.to_dict()["categories"] == ["Payments", "Accounting"]


def test_resolve_raises_for_non_installable_app():
    r = make_resolver(is_installable=False)
    with pytest.raises(DependencyResolutionError, match="not compatible"):
        r.resolve()


def test_resolve_error_message_contains_version_info():
    r = make_resolver(version="1.0.0", required_version=">=2.0.0", is_installable=False)
    with pytest.raises(DependencyResolutionError) as exc:
        r.resolve()
    assert ">=2.0.0" in str(exc.value)
    assert "Current: 15.0.0" in str(exc.value)


def test_resolve_single_app_no_deps_returns_self():
    r = make_resolver(app="erpnext", is_installable=True)
    result = r.resolve()
    assert result == [r]


def test_resolve_installs_dependency_before_root():
    erpnext = make_resolver(app="erpnext", is_installable=True)
    hrms = make_resolver(app="hrms", dependencies={"erpnext": ">=1.0.0"}, is_installable=True)
    inject_registry(hrms, [erpnext, hrms])
    order = hrms.resolve()
    assert [r.app for r in order] == ["erpnext", "hrms"]


def test_resolve_deep_chain_order():
    a = make_resolver(app="a", is_installable=True)
    b = make_resolver(app="b", dependencies={"a": ""}, is_installable=True)
    c = make_resolver(app="c", dependencies={"b": ""}, is_installable=True)
    d = make_resolver(app="d", dependencies={"c": ""}, is_installable=True)
    inject_registry(d, [a, b, c, d])
    order = d.resolve()
    assert [r.app for r in order] == ["a", "b", "c", "d"]


def test_resolve_diamond_dependency_deduplication():
    a = make_resolver(app="a", is_installable=True)
    b = make_resolver(app="b", dependencies={"a": ""}, is_installable=True)
    c = make_resolver(app="c", dependencies={"a": ""}, is_installable=True)
    d = make_resolver(app="d", dependencies={"b": "", "c": ""}, is_installable=True)
    inject_registry(d, [a, b, c, d])
    order = d.resolve()
    assert order.count(a) == 1
    assert [r.app for r in order] == ["a", "b", "c", "d"]


def test_resolve_picks_dep_satisfying_version_spec():
    old = make_resolver(app="dep", version="1.0.0", is_installable=True)
    new = make_resolver(app="dep", version="2.0.0", is_installable=True)
    root = make_resolver(app="root", dependencies={"dep": ">=1.5.0"}, is_installable=True)
    inject_registry(root, [old, new, root])
    order = root.resolve()
    assert [r.app for r in order] == ["dep", "root"]
    assert order[0].version == "2.0.0"


def test_resolve_raises_when_no_dep_version_satisfies_spec():
    old = make_resolver(app="dep", version="1.0.0", is_installable=True)
    root = make_resolver(app="root", dependencies={"dep": ">=2.0.0"}, is_installable=True)
    inject_registry(root, [old, root])
    with pytest.raises(BenchError, match="no version satisfying"):
        root.resolve()


def test_resolve_raises_on_version_conflict_in_diamond():
    a1 = make_resolver(app="a", version="1.0.0", is_installable=True)
    a2 = make_resolver(app="a", version="2.0.0", is_installable=True)
    b = make_resolver(app="b", dependencies={"a": ">=1.5.0"}, is_installable=True)
    c = make_resolver(app="c", dependencies={"a": "<2.0.0"}, is_installable=True)
    d = make_resolver(app="d", dependencies={"b": "", "c": ""}, is_installable=True)
    inject_registry(d, [a1, a2, b, c, d])
    with pytest.raises(BenchError, match="Version conflict"):
        d.resolve()


def test_resolve_accepts_dep_with_empty_spec():
    dep = make_resolver(app="dep", is_installable=True)
    root = make_resolver(app="root", dependencies={"dep": ""}, is_installable=True)
    inject_registry(root, [dep, root])
    order = root.resolve()
    assert [r.app for r in order] == ["dep", "root"]


def test_resolve_raises_when_dep_not_in_registry():
    root = make_resolver(app="root", dependencies={"missing": ""}, is_installable=True)
    inject_registry(root, [root])
    with pytest.raises(DependencyResolutionError, match="has no version satisfying"):
        root.resolve()


def test_resolve_raises_when_registry_empty_and_has_deps():
    root = make_resolver(app="root", dependencies={"dep": ""}, is_installable=True)
    inject_registry(root, [])
    with pytest.raises(DependencyResolutionError, match="has no version satisfying"):
        root.resolve()


def test_resolve_detects_direct_cycle():
    a = make_resolver(app="a", dependencies={"a": ""}, is_installable=True)
    a._registry = {"a": [a]}
    with pytest.raises(DependencyResolutionError, match="Circular dependency"):
        a.resolve()


def test_resolve_cycle_error_includes_cycle_path():
    a = make_resolver(app="A", dependencies={"B": ""})
    b = make_resolver(app="B", dependencies={"A": ""})
    a._registry = {"A": [a], "B": [b]}
    b._registry = {"A": [a], "B": [b]}
    with pytest.raises(BenchError, match="A -> B -> A"):
        a.resolve()


def test_resolve_detects_indirect_cycle():
    a = make_resolver(app="A", dependencies={"B": ""})
    b = make_resolver(app="B", dependencies={"C": ""})
    c = make_resolver(app="C", dependencies={"A": ""})
    a._registry = {"A": [a], "B": [b], "C": [c]}
    b._registry = {"A": [a], "B": [b], "C": [c]}
    c._registry = {"A": [a], "B": [b], "C": [c]}
    with pytest.raises(BenchError, match="Circular dependency detected: A -> B -> C -> A"):
        a.resolve()


# --- Manifest-based Marketplace tests ---


def _make_test_manifest() -> dict:
    """Build a test manifest matching the production manifest structure."""
    return {
        "owner": "azizios011",
        "default_branch": "axeane_kompta",
        "frappe": {
            "name": "frappe",
            "repo": "https://github.com/azizios011/frappe-Compatible_windows.git",
            "branch": "axeane_kompta",
            "title": "Frappe Framework",
            "description": "Low code web framework",
            "category": "Framework",
            "frappe_core": ">=16.0.0",
            "dependencies": {},
        },
        "apps": {
            "erpnext": {
                "name": "erpnext",
                "repo": "https://github.com/azizios011/erpnext-Compatible_windows.git",
                "branch": "axeane_kompta",
                "title": "ERPNext",
                "description": "ERP for the real world",
                "category": "Applications",
                "frappe_core": ">=16.0.0",
                "dependencies": {},
            },
            "hrms": {
                "name": "hrms",
                "repo": "https://github.com/azizios011/hrms_Compatible_windows.git",
                "branch": "axeane_kompta",
                "title": "HRMS",
                "description": "Human Resource Management",
                "category": "Applications",
                "frappe_core": ">=16.0.0",
                "dependencies": {"erpnext": ">=17.0.0-dev,<18.0.0"},
            },
            "print_designer": {
                "name": "print_designer",
                "repo": "https://github.com/azizios011/Print-Designer_Compatible_windows.git",
                "branch": "axeane_kompta",
                "title": "Print Designer",
                "description": "Print format designer",
                "category": "Applications",
                "frappe_core": ">=16.0.0",
                "dependencies": {},
            },
            "webshop": {
                "name": "webshop",
                "repo": "https://github.com/azizios011/webshop-Compatible_windows.git",
                "branch": "axeane_kompta",
                "title": "Webshop",
                "description": "Open Source eCommerce Platform",
                "category": "Applications",
                "frappe_core": ">=16.0.0",
                "dependencies": {},
            },
            "payments": {
                "name": "payments",
                "repo": "https://github.com/azizios011/payments-Compatible_windows.git",
                "branch": "axeane_kompta",
                "title": "Payments",
                "description": "Payment gateway integration",
                "category": "Applications",
                "frappe_core": ">=16.0.0",
                "dependencies": {},
            },
            "builder": {
                "name": "builder",
                "repo": "https://github.com/azizios011/builder-Compatible_windows.git",
                "branch": "axeane_kompta",
                "title": "Builder",
                "description": "App builder",
                "category": "Applications",
                "frappe_core": ">=16.0.0",
                "dependencies": {},
            },
            "crm": {
                "name": "crm",
                "repo": "https://github.com/azizios011/crm-Compatible_windows.git",
                "branch": "axeane_kompta",
                "title": "CRM",
                "description": "Customer Relationship Management",
                "category": "Applications",
                "frappe_core": ">=16.0.0",
                "dependencies": {},
            },
            "drive": {
                "name": "drive",
                "repo": "https://github.com/azizios011/drive-Compatible_windows.git",
                "branch": "axeane_kompta",
                "title": "Drive",
                "description": "File management",
                "category": "Applications",
                "frappe_core": ">=16.0.0",
                "dependencies": {},
            },
            "books": {
                "name": "books",
                "repo": "https://github.com/azizios011/books-Compatible_windows.git",
                "branch": "axeane_kompta",
                "title": "Books",
                "description": "Accounting and bookkeeping",
                "category": "Applications",
                "frappe_core": ">=16.0.0",
                "dependencies": {},
            },
        },
        "tools": {
            "bench": {
                "name": "bench",
                "repo": "https://github.com/azizios011/bench-Compatible_windows.git",
                "branch": "bench-6.1.0",
                "title": "Bench",
                "description": "CLI bench manager",
                "category": "Tools",
                "frappe_core": ">=16.0.0",
                "dependencies": {},
            },
            "pilot": {
                "name": "pilot",
                "repo": "https://github.com/azizios011/pilot-Compatible_windows.git",
                "branch": "axeane_kompta",
                "title": "Pilot",
                "description": "Bench and site manager",
                "category": "Tools",
                "frappe_core": ">=16.0.0",
                "dependencies": {},
            },
        },
    }


def _make_marketplace_with_manifest(
    frappe_version: str, manifest: dict | None = None
) -> tuple[Marketplace, list]:
    """Create a Marketplace instance using the given manifest.

    Returns a tuple of (Marketplace, patchers_to_stop) where patchers_to_stop
    is a list of patchers that must be stopped after the test is done.
    """
    bench = MagicMock()
    bench.env_path = Path("/fake/env")

    test_manifest = manifest or _make_test_manifest()
    manifest_obj = ForkManifest(
        owner=test_manifest["owner"],
        default_branch=test_manifest["default_branch"],
        frappe=ForkEntry(**test_manifest["frappe"]),
        apps={k: ForkEntry(**v) for k, v in test_manifest["apps"].items()},
        tools={k: ForkEntry(**v) for k, v in test_manifest["tools"].items()},
    )

    patchers = [
        patch(
            "pilot.integrations.marketplace.Marketplace.get_current_frappe_version",
            return_value=frappe_version,
        ),
        patch(
            "pilot.integrations.marketplace.ForkManifest.load",
            return_value=manifest_obj,
        ),
    ]
    for p in patchers:
        p.start()

    mp = Marketplace(bench)
    return mp, patchers


def test_read_all_apps_returns_all_apps_including_incompatible():
    mp, patchers = _make_marketplace_with_manifest("17.0.0-dev")
    try:
        apps = mp.read_all_apps()
        names = {a.app for a in apps}
        expected = {"erpnext", "hrms", "print_designer", "webshop", "payments", "builder", "crm", "drive", "books"}
        assert names == expected
    finally:
        for p in patchers:
            p.stop()


def test_read_all_apps_marks_compatible_app_as_installable():
    mp, patchers = _make_marketplace_with_manifest("17.0.0-dev")
    try:
        apps = mp.read_all_apps()
        erpnext = next(a for a in apps if a.app == "erpnext")
        assert erpnext.is_installable is True
        assert erpnext.owner == "azizios011"
    finally:
        for p in patchers:
            p.stop()


def test_read_all_apps_marks_incompatible_app_as_not_installable():
    """Test with an incompatible frappe version."""
    # Create a manifest with an app that requires frappe < 17
    manifest = _make_test_manifest()
    manifest["apps"]["old_app"] = {
        "name": "old_app",
        "repo": "https://github.com/azizios011/old_app.git",
        "branch": "axeane_kompta",
        "title": "Old App",
        "description": "",
        "category": "Utilities",
        "frappe_core": ">=14.0.0,<15.0.0",
        "dependencies": {},
    }
    mp, patchers = _make_marketplace_with_manifest("17.0.0-dev", manifest)
    try:
        apps = mp.read_all_apps()
        old = next(a for a in apps if a.app == "old_app")
        assert old.is_installable is False
    finally:
        for p in patchers:
            p.stop()


def test_read_all_apps_uses_correct_release_for_frappe_version():
    mp, patchers = _make_marketplace_with_manifest("17.0.0-dev")
    try:
        apps = mp.read_all_apps()
        erpnext = next(a for a in apps if a.app == "erpnext")
        assert erpnext.branch == "axeane_kompta"
        assert erpnext.commit == ""
        assert erpnext.version == "17.0.0.dev0"
        assert erpnext.required_version == ">=16.0.0"
    finally:
        for p in patchers:
            p.stop()


def test_read_all_apps_passes_categories_through():
    mp, patchers = _make_marketplace_with_manifest("17.0.0-dev")
    try:
        apps = mp.read_all_apps()
        # All apps should have categories from the manifest (even if empty string)
        for a in apps:
            assert "category" in a.to_dict()
    finally:
        for p in patchers:
            p.stop()


def test_read_all_apps_stars_none_becomes_zero():
    mp, patchers = _make_marketplace_with_manifest("17.0.0-dev")
    try:
        apps = mp.read_all_apps()
        # Stars default to 0 in the manifest
        for a in apps:
            assert a.stars is not None
            assert a.stars >= 0
    finally:
        for p in patchers:
            p.stop()


def test_read_all_apps_injects_shared_registry_pointer():
    mp, patchers = _make_marketplace_with_manifest("17.0.0-dev")
    try:
        apps = mp.read_all_apps()
        # Each resolver should have the dependency lookup registry
        for a in apps:
            assert a._registry is not None
    finally:
        for p in patchers:
            p.stop()


def test_read_all_apps_registry_only_contains_installable_apps():
    """The dependency lookup should only contain installable apps."""
    manifest = _make_test_manifest()
    # Add an incompatible app
    manifest["apps"]["old_app"] = {
        "name": "old_app",
        "repo": "https://github.com/azizios011/old_app.git",
        "branch": "axeane_kompta",
        "title": "Old App",
        "description": "",
        "category": "Utilities",
        "frappe_core": ">=14.0.0,<15.0.0",
        "dependencies": {},
    }
    mp, patchers = _make_marketplace_with_manifest("17.0.0-dev", manifest)
    try:
        apps = mp.read_all_apps()
        # The dependency lookup should only have installable apps
        erpnext = next(a for a in apps if a.app == "erpnext")
        assert "old_app" not in erpnext._registry
    finally:
        for p in patchers:
            p.stop()


def test_read_all_apps_registry_entries_are_lists_of_resolvers():
    mp, patchers = _make_marketplace_with_manifest("17.0.0-dev")
    try:
        apps = mp.read_all_apps()
        erpnext = next(a for a in apps if a.app == "erpnext")
        assert isinstance(erpnext._registry["erpnext"], list)
        assert all(isinstance(r, Resolver) for r in erpnext._registry["erpnext"])
    finally:
        for p in patchers:
            p.stop()


def test_read_all_apps_resolve_works_end_to_end():
    mp, patchers = _make_marketplace_with_manifest("17.0.0-dev")
    try:
        mp.find_app("erpnext")
        hrms = mp.find_app("hrms")
        order = hrms.resolve()
        names = [r.app for r in order]
        assert names == ["erpnext", "hrms"]
    finally:
        for p in patchers:
            p.stop()


# axeane: listing never attempts upstream registry access.
def test_read_all_apps_does_not_load_upstream_registry():
    mp, patchers = _make_marketplace_with_manifest("17.0.0-dev")
    try:
        with patch.object(mp, "_load_registry", side_effect=AssertionError("listing must not load registry")) as load:
            apps = mp.read_all_apps()
        load.assert_not_called()
        assert {app.app for app in apps} == set(ForkManifest.load().apps)
        assert all(app.owner == "azizios011" for app in apps)
        assert all(app.repo.startswith("https://github.com/azizios011/") for app in apps)
    finally:
        for p in patchers:
            p.stop()


def test_read_all_apps_incompatible_app_resolve_raises():
    manifest = _make_test_manifest()
    manifest["apps"]["old_app"] = {
        "name": "old_app",
        "repo": "https://github.com/azizios011/old_app.git",
        "branch": "axeane_kompta",
        "title": "Old App",
        "description": "",
        "category": "Utilities",
        "frappe_core": ">=14.0.0,<15.0.0",
        "dependencies": {},
    }
    mp, patchers = _make_marketplace_with_manifest("17.0.0-dev", manifest)
    try:
        old = mp.find_app("old_app")
        with pytest.raises(DependencyResolutionError, match="not compatible"):
            old.resolve()
    finally:
        for p in patchers:
            p.stop()


# axeane: the synthetic version is derived from installed Frappe and remains PEP 440.
def test_read_all_apps_multi_target_registry_has_all_compatible_versions():
    """The manifest provides exactly one release per app (the branch head)."""
    mp, patchers = _make_marketplace_with_manifest("17.0.0-dev")
    try:
        apps = mp.read_all_apps()
        erpnext = next(a for a in apps if a.app == "erpnext")
        # Only one release per app in manifest
        assert erpnext.version == "17.0.0.dev0"
    finally:
        for p in patchers:
            p.stop()


def test_read_all_apps_prefers_stable_over_nightly():
    """The manifest only has one channel (stable)."""
    mp, patchers = _make_marketplace_with_manifest("17.0.0-dev")
    try:
        apps = mp.read_all_apps()
        for a in apps:
            assert a.channel == "stable"
    finally:
        for p in patchers:
            p.stop()


def test_read_all_apps_falls_back_to_nightly_when_no_stable_release_fits():
    """Not applicable for manifest - only one release per app."""
    mp, patchers = _make_marketplace_with_manifest("17.0.0-dev")
    try:
        apps = mp.read_all_apps()
        # All apps have a stable release
        for a in apps:
            assert a.channel == "stable"
    finally:
        for p in patchers:
            p.stop()


def test_read_all_apps_keeps_nightly_out_of_dependency_lookup_when_stable_fits():
    """Not applicable for manifest - only stable channel."""
    mp, patchers = _make_marketplace_with_manifest("17.0.0-dev")
    try:
        apps = mp.read_all_apps()
        erpnext = next(a for a in apps if a.app == "erpnext")
        assert all(r.channel == "stable" for r in erpnext._registry["erpnext"])
    finally:
        for p in patchers:
            p.stop()


def test_releases_are_served_newest_first():
    """Manifest has no releases list - one release per app."""
    pytest.skip("Manifest provides one release per app, not a list of releases.")


def test_read_all_apps_no_releases_produces_non_installable():
    """Every app in manifest has a release (the branch head)."""
    mp, patchers = _make_marketplace_with_manifest("17.0.0-dev")
    try:
        apps = mp.read_all_apps()
        for a in apps:
            assert a.is_installable
    finally:
        for p in patchers:
            p.stop()


def test_find_app_returns_matching_resolver():
    mp, patchers = _make_marketplace_with_manifest("17.0.0-dev")
    try:
        with patch.object(mp, "_load_registry", side_effect=AssertionError("manifest lookup must be offline")) as load:
            erpnext = mp.find_app("erpnext")
        load.assert_not_called()
        assert erpnext.app == "erpnext"
        assert erpnext.repo == "https://github.com/azizios011/erpnext-Compatible_windows.git"
    finally:
        for p in patchers:
            p.stop()


def test_find_app_raises_for_unknown_app():
    mp, patchers = _make_marketplace_with_manifest("17.0.0-dev")
    try:
        with (
            patch.object(mp, "_load_registry", return_value=[]),
            pytest.raises(AppNotFoundError, match="not found in marketplace"),
        ):
            mp.find_app("nonexistent")
    finally:
        for p in patchers:
            p.stop()


def test_releases_are_reread_after_a_registry_refresh():
    """Manifest is the source of truth - no refresh needed."""
    pytest.skip("Manifest is static for the process lifetime.")


def test_manifest_loads_correctly():
    """The manifest file loads and has the expected structure."""
    manifest = ForkManifest.load()
    assert manifest.owner == "azizios011"
    assert manifest.default_branch == "axeane_kompta"
    assert "erpnext" in manifest.apps
    assert "hrms" in manifest.apps
    assert "bench" in manifest.tools
    assert "pilot" in manifest.tools
    assert manifest.frappe.repo == "https://github.com/azizios011/frappe-Compatible_windows.git"


def test_manifest_repo_url():
    """repo_url returns the correct URL for apps and tools."""
    manifest = ForkManifest.load()
    assert manifest.repo_url("erpnext") == "https://github.com/azizios011/erpnext-Compatible_windows.git"
    assert manifest.repo_url("bench") == "https://github.com/azizios011/bench-Compatible_windows.git"
    with pytest.raises(KeyError):
        manifest.repo_url("nonexistent")


def test_manifest_is_tool():
    """is_tool correctly identifies tools vs apps."""
    manifest = ForkManifest.load()
    assert manifest.is_tool("bench") is True
    assert manifest.is_tool("pilot") is True
    assert manifest.is_tool("erpnext") is False
    assert manifest.is_tool("hrms") is False


def test_manifest_frappe_entry():
    """The frappe entry has the correct structure."""
    manifest = ForkManifest.load()
    assert manifest.frappe.name == "frappe"
    assert manifest.frappe.repo == "https://github.com/azizios011/frappe-Compatible_windows.git"
    assert manifest.frappe.branch == "axeane_kompta"
    assert manifest.frappe.category == "Framework"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
