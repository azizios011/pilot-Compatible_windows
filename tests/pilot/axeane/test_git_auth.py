from __future__ import annotations

import base64

from pilot.axeane.git_auth import authenticated_git_environment


def test_github_token_uses_transient_pilot_git_environment() -> None:
    token = "test-token"
    environment = authenticated_git_environment(
        token,
        "https://github.com/azizios011/pilot-Compatible_windows.git",
        {"AXEANE_GITHUB_TOKEN": token, "PATH": "/usr/bin"},
    )
    settings = {
        environment[f"GIT_CONFIG_KEY_{index}"]: environment[f"GIT_CONFIG_VALUE_{index}"]
        for index in range(int(environment["GIT_CONFIG_COUNT"]))
    }

    assert "AXEANE_GITHUB_TOKEN" not in environment
    assert settings["http.https://github.com/.extraHeader"] == (
        "Authorization: Basic " + base64.b64encode(b"x-access-token:test-token").decode()
    )
