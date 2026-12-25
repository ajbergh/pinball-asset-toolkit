"""Discovery provider contract and offline HTML implementation."""

from pathlib import Path
from typing import Protocol

from pinball_assets.discovery import discover


class DiscoveryProvider(Protocol):
    def collect(self, config: dict) -> dict:
        """Return a versioned discovery catalog."""


class SavedHtmlProvider:
    def __init__(self, path: Path, page_url: str, edition: str = "unverified"):
        self.path = path
        self.page_url = page_url
        self.edition = edition

    def collect(self, config: dict) -> dict:
        return discover(config, self.path, self.page_url, self.edition)


class SeedProvider:
    def collect(self, config: dict) -> dict:
        return discover(config)
