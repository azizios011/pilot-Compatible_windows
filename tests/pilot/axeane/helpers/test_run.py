from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from pilot.axeane.forks import ForkManifest
from pilot.axeane.helpers.run import main


class FakeRunner:
    def __init__(self, outputs=None):
        self.calls = []
        self.outputs = outputs or {}

    def __call__(self, command, **options):
        self.calls.append((command, options.get("cwd")))
        stdout = self.outputs.get(tuple(command), "")
        return subprocess.CompletedProcess(command, 0, stdout, "")


class FakeBench:
    path = None

    def __init__(self, sites=()):
        self.sites_value = sites
        self.config = SimpleNamespace(admin_url="http://localhost:14000")

    def sites(self):
        return [SimpleNamespace(config=SimpleNamespace(name=name)) for name in self.sites_value]


@pytest.fixture
def manifest():
    return ForkManifest.from_data(
        {
            "owner": "example",
            "default_branch": "main",
            "frappe": {"repo": "https://github.com/example/frappe.git"},
            "apps": {
                "erpnext": {
                    "repo": "https://github.com/example/erpnext.git",
                    "branch": "release",
                }
            },
            "tools": {},
        }
    )


@pytest.fixture
def selected_bench(monkeypatch):
    monkeypatch.setenv("AXEANE_BENCH", "demo")


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (["start"], ["pilot", "-b", "demo", "start"]),
        (["stop"], ["pilot", "-b", "demo", "stop"]),
        (["restart"], ["pilot", "-b", "demo", "restart"]),
        (["build"], ["pilot", "-b", "demo", "build", "--force"]),
        (
            ["site", "new.local", "--skip-assets"],
            ["pilot", "-b", "demo", "new-site", "new.local", "--skip-assets"],
        ),
        (
            ["install-app", "site.local", "erpnext", "hrms"],
            ["pilot", "-b", "demo", "install-app", "site.local", "erpnext", "hrms"],
        ),
        (
            ["uninstall-app", "site.local", "erpnext"],
            ["pilot", "-b", "demo", "uninstall-app", "site.local", "erpnext"],
        ),
        (["list-apps"], ["pilot", "-b", "demo", "list-apps"]),
        (
            ["list-apps", "site.local"],
            ["pilot", "-b", "demo", "list-site-apps", "site.local"],
        ),
        (
            ["console", "site.local"],
            ["pilot", "-b", "demo", "frappe", "--site", "site.local", "console"],
        ),
        (
            ["prod", "--domain", "admin.example.test", "--tls"],
            [
                "pilot",
                "-b",
                "demo",
                "setup",
                "production",
                "--admin-domain",
                "admin.example.test",
                "--tls",
            ],
        ),
        (["unprod"], ["pilot", "-b", "demo", "remove", "production"]),
        (["tasks", "status"], ["pilot", "-b", "demo", "tasks", "status"]),
        (["tasks", "start"], ["pilot", "-b", "demo", "tasks", "start"]),
        (["tasks", "stop"], ["pilot", "-b", "demo", "tasks", "stop"]),
        (["processes"], ["pilot", "-b", "demo", "processes", "ls"]),
        (
            ["clone-bench", "copy"],
            ["pilot", "-b", "demo", "clone-bench", "copy"],
        ),
        (
            ["clone-site", "source.local", "copy.local"],
            ["pilot", "-b", "demo", "clone-site", "source.local", "copy.local"],
        ),
        (["upgrade"], ["pilot", "-b", "demo", "admin", "upgrade"]),
    ],
)
def test_direct_run_commands_map_to_pilot(arguments, expected, selected_bench):
    runner = FakeRunner()

    assert main(arguments, runner=runner) == 0
    assert [call[0] for call in runner.calls] == [expected]


def test_init_uses_fork_and_pilot_defaults_and_runs_both_steps(manifest):
    runner = FakeRunner()
    bench = FakeBench()

    assert main(
        ["init", "new-bench", "--admin-password", "secret", "--skip-assets"],
        runner=runner,
        bench_loader=lambda name: bench,
        manifest=manifest,
    ) == 0
    assert [call[0] for call in runner.calls] == [
        [
            "pilot",
            "new",
            "new-bench",
            "--frappe-branch",
            "main",
            "--database",
            "mariadb",
            "--admin-password",
            "secret",
        ],
        ["pilot", "-b", "new-bench", "init", "--skip-frontend"],
    ]


def test_init_uses_admin_password_environment(monkeypatch, manifest):
    monkeypatch.setenv("AXEANE_ADMIN_PASSWORD", "from-env")
    runner = FakeRunner()

    main(["init", "new-bench"], runner=runner, bench_loader=lambda name: FakeBench(), manifest=manifest)

    assert runner.calls[0][0][-2:] == ["--admin-password", "from-env"]


def test_default_bench_is_read_from_pilot_listing(monkeypatch):
    monkeypatch.delenv("AXEANE_BENCH", raising=False)
    listing = "  NAME  MODE         MANAGER  SITES  ADDRESS\n  ○ demo  development  foreground  0  http://localhost:14000\n"
    runner = FakeRunner({("pilot", "ls"): listing})

    assert main(["start"], runner=runner) == 0
    assert [call[0] for call in runner.calls] == [
        ["pilot", "ls"],
        ["pilot", "-b", "demo", "start"],
    ]


def test_ls_lists_benches_without_selecting_one():
    runner = FakeRunner()

    assert main(["ls"], runner=runner) == 0
    assert runner.calls[0][0] == ["pilot", "ls"]


def test_default_bench_fails_when_pilot_lists_multiple(monkeypatch):
    monkeypatch.delenv("AXEANE_BENCH", raising=False)
    listing = "  ○ first  development  foreground  0  http://localhost\n  ○ second  production  systemd  1  https://admin.test\n"
    runner = FakeRunner({("pilot", "ls"): listing})

    assert main(["start"], runner=runner) == 2
    assert len(runner.calls) == 1


def test_get_app_resolves_manifest_fork_and_branch(manifest, selected_bench):
    runner = FakeRunner()

    assert main(["get-app", "erpnext"], runner=runner, manifest=manifest) == 0
    assert runner.calls[0][0] == [
        "pilot",
        "-b",
        "demo",
        "get-app",
        "https://github.com/example/erpnext.git",
        "--branch",
        "release",
    ]


def test_get_app_passes_raw_url_branch_and_unknown_flags(selected_bench):
    runner = FakeRunner()

    main(
        ["get-app", "https://git.example/app.git", "--branch", "feature", "--skip-assets", "--commit", "abc"],
        runner=runner,
    )

    assert runner.calls[0][0] == [
        "pilot",
        "-b",
        "demo",
        "get-app",
        "https://git.example/app.git",
        "--branch",
        "feature",
        "--skip-assets",
        "--commit",
        "abc",
    ]


def test_get_app_rejects_unsupported_overwrite(selected_bench):
    assert main(["get-app", "erpnext", "--overwrite"], runner=FakeRunner()) == 2


def test_site_rejects_legacy_database_options(selected_bench):
    runner = FakeRunner()

    assert main(["site", "new.local", "--db-root-password", "secret"], runner=runner) == 2
    assert runner.calls == []


def test_admin_prints_url_and_sets_password_when_requested(selected_bench, capsys):
    runner = FakeRunner()

    assert main(
        ["admin", "--set-password", "--password", "secret"],
        runner=runner,
        bench_loader=lambda name: FakeBench(),
    ) == 0
    assert runner.calls[0][0] == [
        "pilot",
        "-b",
        "demo",
        "set-admin-password",
        "--password",
        "secret",
    ]
    assert "Admin URL: http://localhost:14000" in capsys.readouterr().out


def test_admin_without_password_only_prints_url(selected_bench):
    runner = FakeRunner()

    assert main(["admin"], runner=runner, bench_loader=lambda name: FakeBench()) == 0
    assert runner.calls == []


def test_use_stores_selected_site_outside_bench_config(selected_bench, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))

    assert main(
        ["use", "site.local"],
        runner=FakeRunner(),
        bench_loader=lambda name: FakeBench(["site.local"]),
    ) == 0
    saved = tmp_path / "pilot" / "axeane" / "benches" / "demo.json"
    assert saved.read_text(encoding="utf-8") == '{"default_site": "site.local"}\n'


def test_clean_uses_pilot_frappe_cache_commands(selected_bench):
    runner = FakeRunner()

    assert main(
        ["clean"],
        runner=runner,
        bench_loader=lambda name: FakeBench(["site.local"]),
    ) == 0
    assert [call[0] for call in runner.calls] == [
        ["pilot", "-b", "demo", "frappe", "--site", "site.local", "clear-cache"],
        ["pilot", "-b", "demo", "frappe", "--site", "site.local", "clear-website-cache"],
    ]


def test_update_queues_pilot_migration_core_without_bench_executable(selected_bench):
    operation = SimpleNamespace(id="migration-1", begin=lambda: "task-1")
    bench = SimpleNamespace(migrations=SimpleNamespace(create_update=lambda: operation))
    runner = FakeRunner()

    assert main(
        ["update", "--reset"],
        runner=runner,
        bench_loader=lambda name: bench,
    ) == 0
    assert runner.calls == []


def test_nuke_decline_runs_no_drop_commands():
    runner = FakeRunner()

    assert main(
        ["nuke", "demo"],
        runner=runner,
        confirm=lambda prompt: False,
        bench_loader=lambda name: FakeBench(["one.local", "two.local"]),
    ) == 0
    assert runner.calls == []


def test_nuke_yes_uses_pilot_drop_commands_only():
    runner = FakeRunner()

    assert main(
        ["nuke", "demo", "--yes"],
        runner=runner,
        bench_loader=lambda name: FakeBench(["one.local"]),
    ) == 0
    assert [call[0] for call in runner.calls] == [
        ["pilot", "--yes", "-b", "demo", "drop-site", "one.local", "--force"],
        ["pilot", "--yes", "-b", "demo", "drop"],
    ]
