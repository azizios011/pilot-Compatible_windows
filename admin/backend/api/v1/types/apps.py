from __future__ import annotations

from typing import Literal, TypedDict


class MarketplaceApp(TypedDict):
    # axeane: owner is sourced from forks.json and used by Admin grouping.
    name: str
    repo: str
    owner: str
    branch: str
    commit: str
    channel: Literal["stable", "nightly"]
    version: str
    frappe_version: str
    required_version: str
    dependencies: dict[str, str]
    is_installable: bool
    is_first_party: bool
    title: str
    description: str
    logo_url: str
    category: str
    categories: list[str]
    stars: int | None
    documentation: str
    website: str
