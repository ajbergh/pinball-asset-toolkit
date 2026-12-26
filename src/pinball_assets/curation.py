"""Operator-controlled candidate selection and acquisition reporting."""

import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from pinball_assets.acquisition import host_approved
from pinball_assets.discovery import catalog_coverage, normalize_url


def curate(catalog: dict, include=(), exclude=()) -> dict:
    included = {normalize_url(url) for url in include}
    excluded = {normalize_url(url) for url in exclude}
    if included & excluded:
        raise ValueError("A candidate cannot be included and excluded together")
    known = {c["url"] for c in catalog["candidates"]}
    if (included | excluded) - known:
        raise ValueError("Curation URL is not in the discovery catalog")
    for candidate in catalog["candidates"]:
        if candidate["url"] in included:
            candidate["excluded"] = False
        elif candidate["url"] in excluded:
            candidate["excluded"] = True
    return catalog


def acquisition_summary(folder: Path, hosts=()) -> dict:
    metadata = folder / "metadata"
    catalog_path = metadata / "discovery.json"
    history_path = metadata / "acquisition.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8")) if catalog_path.exists() else {}
    history = json.loads(history_path.read_text(encoding="utf-8")) if history_path.exists() else []
    latest = {record["url"]: record for record in history}
    candidates = catalog.get("candidates", [])
    eligible = [c for c in candidates if c["kind"] == "image"
                and not c.get("excluded") and c.get("permission") != "denied"]
    statuses = Counter(latest.get(c["url"], {}).get("status", "pending") for c in eligible)
    unapproved = [c for c in eligible if not host_approved(c["url"], hosts)]
    eligible_urls = {candidate["url"] for candidate in eligible}
    failures = [record for record in latest.values() if record["status"] == "failed"]
    return {
        "candidates": len(candidates),
        "eligible_images": len(eligible),
        "excluded": sum(bool(c.get("excluded")) for c in candidates),
        "statuses": dict(sorted(statuses.items())),
        "unapproved_images": len(unapproved),
        "unapproved_hosts": sorted({urlsplit(c["url"]).hostname for c in unapproved}),
        "unique_downloads": len({r["sha256"] for r in history if r.get("sha256")}),
        "failures": [record for record in failures if record["url"] in eligible_urls],
        "inactive_failures": sum(1 for record in failures
                                 if record["url"] not in eligible_urls),
        "coverage": catalog_coverage(catalog),
    }
