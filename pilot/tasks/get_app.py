from dataclasses import dataclass
from typing import ClassVar

from pilot.config import AppConfig
from pilot.core.app import App
from pilot.integrations.marketplace import Marketplace
from pilot.tasks import Task, on_success, step


@dataclass(kw_only=True)
class GetAppTask(Task):
    command: ClassVar[str] = "get-app"
    required_submit_args: ClassVar[tuple[str, ...]] = ("name",)

    repo: str = ""
    branch: str = ""
    marketplace_app: str = ""

    def run(self) -> None:
        """Get the app."""
        self.fetch()

    @on_success
    def reload_workers(self) -> dict:
        """Long-lived web and background workers hold the old app list and
        import map, so they need a restart once this task lands."""
        return {"web_only": False}

    @step("fetch", lambda self: f"Fetch {self.marketplace_app or self.repo}", icon="lucide-download")
    def fetch(self) -> None:
        """Get the app from the marketplace or a repository."""
        if self.marketplace_app:
            resolver = Marketplace(self.bench).find_app(self.marketplace_app)
            app = App(AppConfig(name=resolver.app, repo=resolver.repo, branch=resolver.branch), self.bench)
            commit = resolver.commit
        else:
            app = App.from_repo(self.bench, self.repo, self.branch)
            commit = ""
        app.install(install_dependencies=bool(self.marketplace_app), commit=commit, on_progress=self.report)


if __name__ == "__main__":
    GetAppTask.main()
