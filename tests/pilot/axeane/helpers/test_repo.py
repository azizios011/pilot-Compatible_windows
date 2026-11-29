from __future__ import annotations

import subprocess

from pilot.axeane.forks import ForkManifest
from pilot.axeane.helpers.repo import main


class FakeRunner:
    def __init__(self):
        self.calls = []

    def __call__(self, command, **options):
        self.calls.append((command, options.get("cwd")))
        output = ""
        if command[:3] == ["git", "branch", "--show-current"]:
            output = "axeane_kompta\n"
        elif command[:3] == ["git", "status", "--porcelain"]:
            output = ""
        elif command[:4] == ["git", "rev-list", "--left-right", "--count"]:
            output = "2\t1\n"
        return subprocess.CompletedProcess(command, 0, output, "")


def manifest():
    return ForkManifest.from_data(
        {
            "owner": "example",
            "default_branch": "main",
            "frappe": {"repo": "https://github.com/example/frappe.git"},
            "apps": {
                "erpnext": {"repo": "https://github.com/example/erpnext.git", "branch": "release"},
                "genoffice": {"repo": "https://github.com/example/genoffice.git"},
            },
            "tools": {
                "bench": {"repo": "https://github.com/example/bench.git", "branch": "bench-6.1.0"},
                "pilot": {"repo": "https://github.com/example/pilot.git"},
            },
        }
    )


def test_repo_ls_uses_manifest_keys_urls_and_branches(tmp_path, capsys):
    assert main(["ls"], manifest=manifest(), current_directory=tmp_path) == 0

    output = capsys.readouterr().out
    assert "frappe\thttps://github.com/example/frappe.git\tmain\tno" in output
    assert "erpnext\thttps://github.com/example/erpnext.git\trelease\tno" in output
    assert "bench\thttps://github.com/example/bench.git\tbench-6.1.0\tno" in output
    assert "pilot\thttps://github.com/example/pilot.git\tmain\tno" in output
    assert "genoffice\thttps://github.com/example/genoffice.git\tmain\tno" in output


def test_repo_setup_clones_into_current_directory_and_checks_out_manifest_branch(tmp_path):
    runner = FakeRunner()

    assert main(["erpnext"], runner=runner, manifest=manifest(), current_directory=tmp_path) == 0

    target = tmp_path / "erpnext"
    assert [call[0] for call in runner.calls] == [
        ["git", "clone", "--depth=1", "https://github.com/example/erpnext.git", "erpnext"],
        ["git", "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*"],
        ["git", "fetch", "origin"],
        ["git", "checkout", "release"],
    ]
    assert all(call[1] == (tmp_path if index == 0 else target) for index, call in enumerate(runner.calls))


def test_repo_pull_fetches_and_fast_forwards_without_reset(tmp_path):
    target = tmp_path / "pilot"
    (target / ".git").mkdir(parents=True)
    runner = FakeRunner()

    assert main(["pull", "pilot"], runner=runner, manifest=manifest(), current_directory=tmp_path) == 0

    assert [call[0] for call in runner.calls] == [
        ["git", "branch", "--show-current"],
        ["git", "status", "--porcelain"],
        ["git", "fetch", "origin"],
        ["git", "merge", "--ff-only", "origin/axeane_kompta"],
    ]
    assert all("reset" not in call[0] for call in runner.calls)


def test_repo_pull_refuses_dirty_worktree_before_fetch(tmp_path):
    target = tmp_path / "pilot"
    (target / ".git").mkdir(parents=True)
    runner = FakeRunner()

    def dirty_runner(command, **options):
        result = runner(command, **options)
        if command[:3] == ["git", "status", "--porcelain"]:
            return subprocess.CompletedProcess(command, 0, " M changed.py\n", "")
        return result

    assert main(
        ["pull", "pilot"], runner=dirty_runner, manifest=manifest(), current_directory=tmp_path
    ) == 2
    assert [call[0] for call in runner.calls] == [
        ["git", "branch", "--show-current"],
        ["git", "status", "--porcelain"],
    ]


def test_repo_status_reports_branch_divergence_and_worktree_state(tmp_path, capsys):
    target = tmp_path / "pilot"
    (target / ".git").mkdir(parents=True)
    runner = FakeRunner()

    assert main(["status", "pilot"], runner=runner, manifest=manifest(), current_directory=tmp_path) == 0

    assert "pilot: branch=axeane_kompta ahead=2 behind=1 clean" in capsys.readouterr().out
