"""Download selected image candidates and retain source evidence."""

import hashlib
import io
import json
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image

from pinball_assets.core import ingest
from pinball_assets.discovery import discover, merge_catalog

EXTENSIONS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "TIFF": ".tiff",
              "GIF": ".gif", "BMP": ".bmp"}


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
            batch = discover(config, path, url, seed.get("edition", "unverified"))
            catalog = merge_catalog(catalog, batch)
        except (OSError, ValueError) as exc:
            errors.append({"url": url, "error": str(exc)})
    return catalog, errors


def acquire_images(folder: Path, catalog: dict, client, limit=50):
    """Fetch only selected image candidates, preserving bytes and URL provenance."""
    if limit < 1:
        raise ValueError("limit must be positive")
    cache = folder / "downloads"
    cache.mkdir(parents=True, exist_ok=True)
    records = []
    candidates = [c for c in catalog["candidates"] if c["kind"] == "image"
                  and c.get("permission") != "denied" and not c.get("excluded")]
    candidates.sort(key=lambda c: (min((s["priority"] for s in c["sources"]), default=100),
                                   c["url"]))
    for candidate in candidates[:limit]:
        url = candidate["url"]
        record = {"url": url, "sources": candidate["sources"],
                  "permission": candidate.get("permission", "unknown"),
                  "observed_at": datetime.now(UTC).isoformat()}
        try:
            body, mime = client.get(url)
            if not mime.startswith("image/"):
                raise ValueError("Expected image content type")
            with Image.open(io.BytesIO(body)) as image:
                extension = EXTENSIONS.get(image.format)
                image.verify()
            if extension is None:
                raise ValueError("Unsupported image format")
            digest = hashlib.sha256(body).hexdigest()
            path = cache / (digest + extension)
            path.write_bytes(body)
            record.update({"sha256": digest, "status": "downloaded",
                           "file": path.name, "bytes": len(body)})
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            record.update({"status": "failed", "error": str(exc)})
        records.append(record)
    metadata = folder / "metadata"
    metadata.mkdir(parents=True, exist_ok=True)
    target = metadata / "acquisition.json"
    previous = json.loads(target.read_text(encoding="utf-8")) if target.exists() else []
    target.write_text(json.dumps(previous + records, indent=2), encoding="utf-8")
    # The existing ingestion API prohibits sources inside its workspace.
    return records


def import_downloads(folder: Path):
    """Import cached downloads using a sibling staging directory."""
    import shutil
    import tempfile

    with tempfile.TemporaryDirectory(dir=folder.parent) as staging:
        for path in (folder / "downloads").iterdir():
            if path.is_file():
                shutil.copyfile(path, Path(staging) / path.name)
        return ingest(folder, Path(staging))
