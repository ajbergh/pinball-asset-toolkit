"""Download selected image candidates and retain source evidence."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image

from pinball_assets.core import ingest, sha256
from pinball_assets.discovery import discover, merge_catalog

EXTENSIONS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "TIFF": ".tiff",
              "GIF": ".gif", "BMP": ".bmp"}


def host_approved(url: str, hosts) -> bool:
    """Candidates on hosts the operator has not approved are never attempted."""
    return urlsplit(url).hostname in {host.lower() for host in hosts}


def live_discover(config, client, folder: Path):
    catalog = discover(config)
    errors = []
    cache = folder / "pages"
    cache.mkdir(parents=True, exist_ok=True)
    for seed in config.get("discovery", {}).get("seeds", []):
        if seed.get("kind", "page") != "page":
            continue
        url = seed["url"]
        try:
            body, mime = client.get(url)
            if mime not in {"text/html", "application/xhtml+xml"}:
                raise ValueError("Expected HTML")
            path = cache / (hashlib.sha256(url.encode()).hexdigest() + ".html")
            path.write_text(body.decode("utf-8", errors="replace"), encoding="utf-8")
            final_url = getattr(client, "final_url", None) or url
            batch = discover(config, path, final_url, seed.get("edition", "unverified"))
            for candidate in batch["candidates"]:
                for source in candidate["sources"]:
                    if source["page_url"] == final_url:
                        source["requested_page_url"] = url
                        source["priority"] = seed.get("priority", 100)
            catalog = merge_catalog(catalog, batch)
        except (OSError, ValueError) as exc:
            errors.append({"url": url, "error": str(exc)})
    return catalog, errors


def acquire_images(folder: Path, catalog: dict, client, limit=50, refresh=False):
    """Fetch only selected image candidates, preserving bytes and URL provenance."""
    if limit < 1:
        raise ValueError("limit must be positive")
    cache = folder / "downloads"
    cache.mkdir(parents=True, exist_ok=True)
    metadata = folder / "metadata"
    metadata.mkdir(parents=True, exist_ok=True)
    target = metadata / "acquisition.json"
    previous = json.loads(target.read_text(encoding="utf-8")) if target.exists() else []
    cached = {r["url"]: r for r in previous if r["status"] in {"downloaded", "cached"}}
    attempts = {}
    for record in previous:
        if record['status'] in {'downloaded', 'failed'}:
            url = record['url']
            attempts[url] = attempts.get(url, 0) + 1
    records = []

    def checkpoint(record):
        records.append(record)
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(previous + records, indent=2), encoding="utf-8")
        temporary.replace(target)

    candidates = [c for c in catalog["candidates"] if c["kind"] == "image"
                  and c.get("permission") != "denied" and not c.get("excluded")]
    approved = getattr(client, "hosts", None)
    if approved:
        # Never spend the attempt limit or a request on an unapproved host.
        candidates = [c for c in candidates if host_approved(c["url"], approved)]
    def rank(candidate):
        widths = [
            int(s["evidence"][:-1]) for s in candidate["sources"]
            if s.get("evidence", "").endswith("w") and s["evidence"][:-1].isdigit()
        ]
        return (attempts.get(candidate["url"], 0),
                min((s["priority"] for s in candidate["sources"]), default=100),
                -max(widths, default=0), candidate["url"])

    candidates.sort(key=rank)
    new_attempts = 0
    for candidate in candidates:
        url = candidate["url"]
        record = {"url": url, "sources": candidate["sources"],
                  "permission": candidate.get("permission", "unknown"),
                  "observed_at": datetime.now(UTC).isoformat()}
        try:
            old = cached.get(url)
            if old and not refresh:
                name = old["file"]
                path = cache / name
                if (Path(name).name == name and path.is_file()
                        and not path.is_symlink() and sha256(path) == old["sha256"]):
                    record.update({k: old[k] for k in ("sha256", "file", "bytes")})
                    record["final_url"] = old.get("final_url", url)
                    record["status"] = "cached"
                    checkpoint(record)
                    continue
            if new_attempts >= limit:
                continue
            new_attempts += 1
            partial = cache / (hashlib.sha256(url.encode()).hexdigest() + ".part")
            info = client.fetch(url, partial)
            record["final_url"] = info.get("final_url") or url
            record["resumed"] = bool(info.get("resumed"))
            if not info["content_type"].startswith("image/"):
                partial.unlink(missing_ok=True)
                raise ValueError("Expected image content type")
            try:
                with Image.open(partial) as image:
                    extension = EXTENSIONS.get(image.format)
                    image.verify()
            except (OSError, ValueError, Image.DecompressionBombError):
                partial.unlink(missing_ok=True)
                raise
            if extension is None:
                partial.unlink(missing_ok=True)
                raise ValueError("Unsupported image format")
            digest = sha256(partial)
            path = cache / (digest + extension)
            partial.replace(path)
            record.update({"sha256": digest, "status": "downloaded",
                           "file": path.name, "bytes": info["bytes"]})
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            record.update({"status": "failed", "error": str(exc)})
        checkpoint(record)
    if not target.exists():
        target.write_text("[]", encoding="utf-8")
    return records


def import_downloads(folder: Path):
    """Import cached downloads using a sibling staging directory."""
    import shutil
    import tempfile

    with tempfile.TemporaryDirectory(dir=folder.parent) as staging:
        history = json.loads(
            (folder / "metadata" / "acquisition.json").read_text(encoding="utf-8")
        )
        for record in history:
            name = record.get("file")
            if not name or Path(name).name != name:
                continue
            path = folder / "downloads" / name
            if path.is_file() and not path.is_symlink() and sha256(path) == record.get("sha256"):
                shutil.copyfile(path, Path(staging) / name)
        added = ingest(folder, Path(staging))
    manifest = folder / "metadata" / "assets.json"
    assets = json.loads(manifest.read_text(encoding="utf-8"))
    records = json.loads((folder / "metadata" / "acquisition.json").read_text(encoding="utf-8"))
    for asset in assets:
        evidence = asset.setdefault("source_urls", [])
        for record in records:
            if record.get("sha256") == asset["sha256"] and record not in evidence:
                evidence.append(record)
        labels = {
            source.get("edition") for record in evidence
            for source in record.get("sources", [])
            if source.get("edition") not in {None, "unverified"}
        }
        if asset.get("edition", "unverified") == "unverified" and len(labels) == 1:
            asset["edition"] = labels.pop()
        if evidence:
            asset["source_paths"] = [
                p for p in asset["source_paths"] if Path(p).is_file()
            ]
    temporary = manifest.with_suffix(".tmp")
    temporary.write_text(json.dumps(assets, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(manifest)
    return added
