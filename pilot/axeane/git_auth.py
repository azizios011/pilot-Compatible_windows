from __future__ import annotations

import os
import sys

from pilot.integrations.git import provider_for_repo
from pilot.internal.git import git_env


def authenticated_git_environment(
    token: str, repository: str, base: dict[str, str] | None = None
) -> dict[str, str]:
    """Build the same transient Git auth environment Pilot uses for a stored token."""
    provider = provider_for_repo(repository, token)
    if provider is None:
        raise ValueError("A GitHub repository URL is required for token authentication.")
    environment = dict(os.environ if base is None else base)
    environment.pop("AXEANE_GITHUB_TOKEN", None)
    return git_env(provider.auth_config(repository), environment)


def main() -> None:
    """Run a command with transient GitHub authorization, never storing the token."""
    arguments = sys.argv[1:]
    if not arguments:
        raise SystemExit("A command is required.")

    environment = os.environ.copy()
    token = environment.pop("AXEANE_GITHUB_TOKEN", "")
    if token:
        repository = environment.get("PILOT_REPO_URL", "")
        environment = authenticated_git_environment(token, repository, environment)
    os.execvpe(arguments[0], arguments, environment)


if __name__ == "__main__":
    main()
