"""Export the deduplicated final reference set as processed PNGs and an optional clean-up.

``finalize`` turns an analyzed workspace into a portable deliverable:

* one processed PNG per near-duplicate cluster representative, grouped by edition;
* a manifest next to the PNGs with provenance, SHA-256s and merge evidence;
* a ZIP that contains **only** those final PNG files (no work trees or metadata);
* optional clean-up of the intermediate working directories after the ZIP is written.

Original bytes are never modified. ``--clean-work`` is opt-in and removes only regenerable
working trees (originals and metadata stay); ``--discard-originals`` is a separate opt-in
flag that additionally removes ``originals/``. Both run only after the ZIP passes CRC
integrity checks and every archived PNG's SHA-256 matches ``final/manifest.json``.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageFont, ImageOps

from pinball_assets.core import process, sha256
from pinball_assets.quality import analyze, load_assets, write_quality

FINAL_SCHEMA_VERSION = 1
WORK_DIRS = (
    "downloads", "processed", "pages", "browser",
    "rectified", "aligned", "parts", "composite", "overlays",
)
SITE_LABELS = {
    "site-assets.plasmic.app": "stern",
    "www.sternpinball.com": "stern",
    "sternpinball.com": "stern",
    "pinballtycoon.com": "tycoon",
    "www.pinballtycoon.com": "tycoon",
    "operationpinball.com": "operationpinball",
}
FIELD_LABELS = {
    "backglass": "backglass",
    "playfield": "playfield",
    "game fan layout": "fan-layout",
    "left facing cabinet": "left-facing-cabinet",
    "front facing cabinet": "front-facing-cabinet",
    "right facing cabinet": "right-facing-cabinet",
}


def _slug(value: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", value.lower())).strip("-")


def _source_info(asset: dict) -> tuple[str, str, str]:
    """Return (image URL, source page URL, evidence) from the asset's acquisition record."""
    for record in asset.get("source_urls", []):
        url = record.get("final_url") or record.get("url") or ""
        sources = record.get("sources") or [{}]
        source = sources[0]
        return url, source.get("page_url", ""), source.get("evidence", "")
    return "", "", ""


def _host_label(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    if host in SITE_LABELS:
        return SITE_LABELS[host]
    label = _slug(host.removeprefix("www.").split(".")[0])
    return label or "local"


def _evidence_label(evidence: str) -> str:
    match = re.search(r"gameModels\[[^\]]+\]/([^()]+)", evidence)
    if not match:
        return ""
    field = match.group(1).strip()
    if field.lower().startswith("cabinet features"):
        index = re.search(r"\[(\d+)\]", field)
        return f"cabinet-feature-{int(index.group(1)) + 1:02d}" if index else "cabinet-feature"
    if field.lower().startswith("playfield features"):
        index = re.search(r"\[(\d+)\]", field)
        return f"playfield-feature-{int(index.group(1)) + 1:02d}" if index else "playfield-feature"
    return FIELD_LABELS.get(field.lower(), _slug(field))


def _final_name(asset: dict) -> str:
    url, _page, evidence = _source_info(asset)
    host = _host_label(url)
    label = _evidence_label(evidence)
    if not label:
        stem = Path(urlsplit(url).path).stem if url else ""
        if not stem or len(stem) < 2 or re.fullmatch(r"[0-9a-fA-F]{16,}", stem):
            label = asset["id"]
        else:
            label = _slug(stem)
    return f"{host}-{label}.png"


def _contact_sheet(path: Path, entries: list[dict], final_dir: Path) -> None:
    if not entries:
        return
    try:
        font = ImageFont.truetype("arial.ttf", 13)
    except OSError:
        font = ImageFont.load_default()
    columns = 4
    cell_width, cell_height = 380, 300
    rows = (len(entries) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * cell_width, rows * cell_height), (26, 26, 26))
    draw = ImageDraw.Draw(sheet)
    for index, entry in enumerate(entries):
        with Image.open(final_dir / entry["file"]) as image:
            image = image.convert("RGBA")
            canvas = Image.new("RGB", image.size, (255, 255, 255))
            canvas.paste(image, mask=image.getchannel("A"))
        canvas = ImageOps.contain(canvas, (cell_width - 8, cell_height - 40))
        row, column = divmod(index, columns)
        x, y = column * cell_width, row * cell_height
        sheet.paste(canvas, (x + 4 + (cell_width - 8 - canvas.width) // 2,
                             y + 4 + (cell_height - 40 - canvas.height) // 2))
        draw.text((x + 5, y + cell_height - 34), Path(entry["file"]).name[:44],
                  fill=(255, 255, 255), font=font)
        draw.text((x + 5, y + cell_height - 18),
                  f"{entry['width']}x{entry['height']}  {entry['source_host']}  "
                  f"collapsed={entry['duplicate_count'] - 1}",
                  fill=(170, 225, 175), font=font)
    sheet.save(path, quality=88)


def _remove_tree(target: Path) -> None:
    if target.is_symlink() or target.is_file():
        target.unlink()
    elif target.is_dir():
        shutil.rmtree(target)


def clean_working_trees(folder: Path) -> list[str]:
    """Remove regenerable working trees; keep originals/, final/ and metadata/."""
    removed = []
    for name in WORK_DIRS:
        target = folder / name
        if not target.exists() and not target.is_symlink():
            continue
        _remove_tree(target)
        removed.append(name)
    return removed


def discard_originals_tree(folder: Path) -> list[str]:
    """Remove originals/ only after the caller has verified the final archive."""
    target = folder / "originals"
    if not target.exists() and not target.is_symlink():
        return []
    _remove_tree(target)
    return ["originals"]


def verify_final_archive(archive: Path, final_dir: Path, entries: list[dict]) -> None:
    """Verify ZIP CRC integrity and manifest SHA-256s before any working tree is deleted."""
    expected = {entry["file"]: entry["png_sha256"] for entry in entries}
    if len(expected) != len(entries):
        raise ValueError("Final manifest has duplicate or missing file entries")
    for entry in entries:
        path = final_dir / entry["file"]
        if not path.is_file():
            raise ValueError(f"Final PNG missing: {entry['file']}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry["png_sha256"]:
            raise ValueError(f"Final PNG does not match manifest SHA-256: {entry['file']}")
    with zipfile.ZipFile(archive) as bundle:
        bad = bundle.testzip()
        if bad is not None:
            raise ValueError(f"Final archive CRC verification failed: {bad}")
        names = bundle.namelist()
        if sorted(names) != sorted(expected):
            raise ValueError("Final archive entries do not match manifest file list")
        for name in names:
            digest = hashlib.sha256(bundle.read(name)).hexdigest()
            if digest != expected[name]:
                raise ValueError(f"Final archive entry does not match manifest SHA-256: {name}")


def export_final(folder: Path, config: dict, clean_work: bool = False,
                 discard_originals: bool = False,
                 archive_path: Path | None = None) -> dict:
    """Write final deduplicated processed PNGs, manifest and PNG-only ZIP.

    Runs ``process`` to refresh working PNGs and ``analyze`` to refresh verified clusters,
    then copies one processed PNG per cluster representative into ``final/<edition>/``.
    The ZIP contains only those ``.png`` files (relative paths such as
    ``premium/stern-backglass.png``); the manifest and contact sheets stay in ``final/``.
    ``clean_work=True`` removes regenerable working trees (keeping originals/ and metadata/)
    and ``discard_originals=True`` additionally removes originals/, both only after the ZIP
    passes CRC and manifest SHA-256 verification.
    """
    process(folder, config.get("processing", {}).get("crop"))
    quality = analyze(folder)
    write_quality(folder, quality)
    assets = load_assets(folder)
    by_id = {asset["id"]: asset for asset in assets}
    quality_by_id = {entry["id"]: entry for entry in quality["assets"]}
    entries_in = [by_id[entry["id"]] for entry in quality["assets"]
                  if entry.get("representative")]
    if not entries_in:
        raise ValueError("Workspace has no assets to finalize")

    final_dir = folder / "final"
    if final_dir.exists():
        shutil.rmtree(final_dir)
    final_dir.mkdir(parents=True)

    used_names: set[str] = set()
    entries: list[dict] = []
    for asset in entries_in:
        metrics = quality_by_id[asset["id"]]
        edition = asset.get("edition", "unverified") or "unverified"
        edition_slug = _slug(edition) or "unverified"
        name = _final_name(asset)
        key = f"{edition_slug}/{name}"
        if key in used_names:
            name = f"{Path(name).stem}-{asset['id'][:8]}.png"
            key = f"{edition_slug}/{name}"
        used_names.add(key)
        target_dir = final_dir / edition_slug
        target_dir.mkdir(parents=True, exist_ok=True)
        processed = folder / asset["processed"]
        if not processed.is_file():
            raise ValueError(f"Processed PNG missing: {processed}")
        target = target_dir / name
        shutil.copyfile(processed, target)
        url, page, evidence = _source_info(asset)
        cluster = next(c for c in quality["clusters"] if c["cluster"] == metrics["cluster"])
        evidence_item = next(e for e in cluster["evidence"] if e["id"] == asset["id"])
        collapsed = []
        for member_id in cluster["members"]:
            if member_id == asset["id"]:
                continue
            member = by_id[member_id]
            member_url, _member_page, _member_evidence = _source_info(member)
            collapsed.append({
                "id": member["id"], "sha256": member["sha256"],
                "width": member["width"], "height": member["height"],
                "edition": member.get("edition", "unverified"),
                "source_url": member_url,
            })
        entries.append({
            "id": asset["id"],
            "original_sha256": asset["sha256"],
            "png_sha256": sha256(target),
            "edition": edition,
            "file": f"{edition_slug}/{name}",
            "width": metrics["width"],
            "height": metrics["height"],
            "bytes": target.stat().st_size,
            "source_host": (urlsplit(url).hostname or "") if url else "local",
            "source_url": url,
            "source_page_url": page,
            "source_evidence": evidence,
            "license": asset.get("license", "unknown"),
            "merge_reason": evidence_item["merge_reason"],
            "dhash_distance": evidence_item["dhash_distance"],
            "content_correlation": evidence_item["content_correlation"],
            "duplicate_count": metrics["duplicate_count"],
            "duplicates_collapsed": sorted(m["source_url"] for m in collapsed),
            "members": sorted(collapsed, key=lambda m: m["sha256"]),
        })
    entries.sort(key=lambda entry: entry["file"])

    by_edition: dict[str, int] = {}
    by_source: dict[str, int] = {}
    for entry in entries:
        by_edition[entry["edition"]] = by_edition.get(entry["edition"], 0) + 1
        by_source[entry["source_host"]] = by_source.get(entry["source_host"], 0) + 1
    manifest = {
        "schema_version": FINAL_SCHEMA_VERSION,
        "machine": config.get("machine", {}),
        "scope": "final deduplicated processed PNG reference set",
        "selection": ("one processed PNG per verified near-duplicate cluster representative "
                      "(quality.json); resolution first, then sharpness"),
        "summary": {
            "originals": len(assets),
            "clusters": len(quality["clusters"]),
            "final_images": len(entries),
            "collapsed_duplicates": len(assets) - len(entries),
            "by_edition": by_edition,
            "by_source": by_source,
            "content_correlation_threshold": quality.get("content_correlation_threshold"),
            "dhash_content_rejections": quality.get("dhash_content_rejections", 0),
            "licenses": "all unknown; redistribution not approved",
        },
        "source_pages": sorted({entry["source_page_url"] for entry in entries
                                if entry["source_page_url"]}),
        "assets": entries,
    }
    (final_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    editions = sorted({Path(entry["file"]).parent.name for entry in entries})
    for edition_slug in editions:
        group = [entry for entry in entries if Path(entry["file"]).parent.name == edition_slug]
        _contact_sheet(final_dir / f"{edition_slug}-contact-sheet.jpg", group, final_dir)

    archive = archive_path or (folder.parent / f"{folder.name}-final.zip")
    archive.parent.mkdir(parents=True, exist_ok=True)
    png_files = sorted(final_dir.rglob("*.png"))
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in png_files:
            info = zipfile.ZipInfo(path.relative_to(final_dir).as_posix(),
                                   date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            bundle.writestr(info, path.read_bytes())
    with zipfile.ZipFile(archive) as bundle:
        names = bundle.namelist()
    if len(names) != len(entries) or any(not name.endswith(".png") for name in names):
        raise ValueError("Final archive verification failed")
    verify_final_archive(archive, final_dir, entries)

    cleaned: list[str] = []
    if clean_work:
        cleaned.extend(clean_working_trees(folder))
    if discard_originals:
        cleaned.extend(discard_originals_tree(folder))
    return {
        "archive": str(archive),
        "final_dir": str(final_dir),
        "final_images": len(entries),
        "by_edition": by_edition,
        "by_source": by_source,
        "collapsed_duplicates": len(assets) - len(entries),
        "archive_entries": len(names),
        "archive_verified": True,
        "cleaned": cleaned,
    }
