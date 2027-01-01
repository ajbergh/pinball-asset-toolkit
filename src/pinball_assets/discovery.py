"""Offline-first discovery from curated URLs and saved public HTML."""

from __future__ import annotations

import json
from collections import Counter
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit

from pinball_assets.manifests import validate_instance

CATALOG_SCHEMA_VERSION = 1


def normalize_url(value: str, base: str = "") -> str:
    parsed = urlsplit(urljoin(base, value.strip()))
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Expected an HTTP(S) URL")
    if parsed.username or parsed.password:
        raise ValueError("Credentials in URLs are prohibited")
    return urlunsplit((parsed.scheme, parsed.netloc.lower(), parsed.path or "/", parsed.query, ""))


class GalleryParser(HTMLParser):
    """Extract image and document candidates without making network requests."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.json_parts = None

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "script" and values.get("type") == "application/ld+json":
            self.json_parts = []
        if tag in {"img", "source"}:
            for key in ("src", "data-src", "data-original", "data-full", "data-large-image",
                        "data-full-url", "data-large_image"):
                if values.get(key):
                    self.links.append((values[key], "image", key))
            for key in ("srcset", "data-srcset"):
                for item in (values.get(key) or "").split(","):
                    parts = item.strip().split()
                    if parts:
                        self.links.append((parts[0], "image", " ".join(parts[1:])))
        if tag == "a" and values.get("href"):
            href = values["href"]
            path = urlsplit(href).path.lower()
            if path.endswith(".pdf"):
                self.links.append((href, "document", "link"))
            elif path.endswith((".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff")):
                self.links.append((href, "image", "link"))
        if (
            tag == "meta"
            and values.get("property") in {"og:image", "og:image:secure_url"}
            and values.get("content")
        ):
            self.links.append((values["content"], "image", "og:image"))


    def handle_data(self, data):
        if self.json_parts is not None:
            self.json_parts.append(data)

    def handle_endtag(self, tag):
        if tag != "script" or self.json_parts is None:
            return
        raw = "".join(self.json_parts)
        self.json_parts = None
        try:
            data = json.loads(raw)
        except (ValueError, RecursionError):
            return
        stack = [data]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(item)
            elif isinstance(item, dict):
                for key, value in item.items():
                    if key in {"image", "contentUrl", "thumbnailUrl"}:
                        values = value if isinstance(value, list) else [value]
                        for entry in values:
                            if isinstance(entry, str):
                                self.links.append((entry, "image", "jsonld:" + key))
                            elif isinstance(entry, dict):
                                for field in ("url", "contentUrl"):
                                    if isinstance(entry.get(field), str):
                                        self.links.append((entry[field], "image", "jsonld:" + field))
                    if isinstance(value, (dict, list)):
                        stack.append(value)


def discover(config: dict, html_path: Path | None = None, page_url: str | None = None,
             edition: str = "unverified", observed_at: str | None = None) -> dict:
    """Collect candidates; edition labels are supplied evidence, not inferred facts."""
    machine = config["machine"]
    if edition != "unverified" and edition not in machine.get("editions", []):
        raise ValueError("Unknown machine edition")
    if html_path is not None and not page_url:
        raise ValueError("Saved HTML requires its original page URL")
    candidates = {}
    timestamp = observed_at or datetime.now(UTC).isoformat()

    def add(raw, kind, source, label, evidence, priority):
        try:
            url = normalize_url(raw, source)
        except ValueError:
            return
        record = candidates.setdefault(url, {"url": url, "kind": kind, "sources": [],
                                              "permission": "unknown"})
        provenance = {"page_url": source, "edition": label, "evidence": evidence,
                      "priority": priority, "observed_at": timestamp}
        if provenance not in record["sources"]:
            record["sources"].append(provenance)

    for seed in config.get("discovery", {}).get("seeds", []):
        url = normalize_url(seed["url"])
        # Curated image seeds may name the page they were curated from and the
        # evidence (field, caption, filename) instead of using the image as its own page.
        source = normalize_url(seed.get("page_url", seed["url"]))
        label = seed.get("edition", "unverified")
        if label != "unverified" and label not in machine.get("editions", []):
            raise ValueError("Unknown seed edition")
        add(url, seed.get("kind", "page"), source, label,
            seed.get("evidence", "configured seed"), seed.get("priority", 100))
    if html_path is not None:
        source = normalize_url(page_url)
        parser = GalleryParser()
        parser.feed(html_path.read_text(encoding="utf-8"))
        parser.close()
        priority = min((seed.get("priority", 100) for seed in config.get("discovery", {})
                        .get("seeds", []) if normalize_url(seed["url"]) == source), default=50)
        for raw, kind, evidence in parser.links:
            add(raw, kind, source, edition, evidence, priority)
    return {"schema_version": CATALOG_SCHEMA_VERSION, "machine": machine,
            "candidates": sorted(candidates.values(), key=lambda x: x["url"])}


def merge_catalog(previous: dict, current: dict) -> dict:
    """Merge observations without losing source or edition evidence."""
    if previous["schema_version"] != current["schema_version"]:
        raise ValueError("Incompatible catalog schema")
    if previous["machine"]["id"] != current["machine"]["id"]:
        raise ValueError("Cannot merge different machines")
    records = {}
    for catalog in (previous, current):
        for candidate in catalog["candidates"]:
            record = records.setdefault(candidate["url"], {
                **candidate, "sources": [],
            })
            if record["kind"] == "page" and candidate["kind"] != "page":
                record["kind"] = candidate["kind"]
            for source in candidate["sources"]:
                if source not in record["sources"]:
                    record["sources"].append(source)
    return {**current, "candidates": sorted(records.values(), key=lambda x: x["url"])}


def validate_catalog(catalog: dict) -> None:
    """Raise ValueError when a discovery catalog does not match the shipped schema."""
    if catalog.get("schema_version") != CATALOG_SCHEMA_VERSION:
        raise ValueError("Unsupported discovery catalog schema version")
    validate_instance("discovery-catalog", catalog)


def catalog_coverage(catalog: dict) -> dict:
    """Summarise what a discovery catalog covers: kinds, permissions, hosts and gaps."""
    candidates = catalog.get("candidates", []) if isinstance(catalog, dict) else []
    kinds = Counter(candidate.get("kind", "unknown") for candidate in candidates)
    permissions = Counter(candidate.get("permission", "unknown") for candidate in candidates)
    hosts = {urlsplit(candidate["url"]).hostname or "" for candidate in candidates}
    pages = {source.get("page_url") for candidate in candidates
             for source in candidate.get("sources", []) if source.get("page_url")}
    return {
        "candidates": len(candidates),
        "by_kind": dict(sorted(kinds.items())),
        "by_permission": dict(sorted(permissions.items())),
        "hosts": len(hosts),
        "source_pages": len(pages),
        "excluded": sum(1 for candidate in candidates if candidate.get("excluded")),
        "without_sources": sum(1 for candidate in candidates if not candidate.get("sources")),
    }


def write_discovery(folder: Path, result: dict, replace: bool = False) -> Path:
    target = folder / "metadata" / "discovery.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and not replace:
        result = merge_catalog(json.loads(target.read_text(encoding="utf-8")), result)
    validate_catalog(result)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(target)
    return target
