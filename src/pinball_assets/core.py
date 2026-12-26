"""Local asset acquisition, processing, and reproducible export primitives."""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import yaml
from PIL import Image, ImageOps, UnidentifiedImageError

FORMATS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp", ".gif"}


def load_config(config_path: Path) -> dict:
    """Read YAML and validate minimal version-zero fields."""
    data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("machine"), dict):
        raise TypeError("Configuration requires a machine object")
    machine_id = data["machine"].get("id")
    if not isinstance(machine_id, str) or not machine_id:
        raise ValueError("machine.id must be a nonempty string")
    if any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-" for c in machine_id):
        raise ValueError("machine.id may use only lowercase letters, digits, and hyphens")
    raw_workspace = data.get("workspace", f"output/{machine_id}")
    workspace = Path(raw_workspace)
    if workspace.is_absolute() or ".." in workspace.parts:
        raise ValueError("workspace must be a relative path without traversal")
    return data


def workspace_path(config_path: Path, config: dict) -> Path:
    """Resolve a relative workspace from project root (parent of configs/)."""
    location = config_path.resolve().parent
    root = location.parent.parent if location.parent.name == "configs" else Path.cwd()
    return (root / config.get("workspace", f"output/{config['machine']['id']}")).resolve()


def initialize(folder: Path) -> None:
    for name in ("originals", "processed", "metadata"):
        (folder / name).mkdir(parents=True, exist_ok=True)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_manifest(folder: Path) -> list[dict]:
    path = folder / "metadata" / "assets.json"
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise TypeError("Invalid asset manifest")
    return data


def _write_manifest(folder: Path, assets: list[dict]) -> None:
    target = folder / "metadata" / "assets.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(assets, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def ingest(folder: Path, input_dir: Path) -> int:
    """Copy local images without modifying source bytes, deduplicated by SHA-256."""
    initialize(folder)
    if not input_dir.is_dir():
        raise ValueError(f"Input directory does not exist: {input_dir}")
    if input_dir.resolve() == folder.resolve() or folder.resolve() in input_dir.resolve().parents:
        raise ValueError("Input must not be the workspace")
    assets = _read_manifest(folder)
    existing = {a["sha256"]: a for a in assets}
    added = 0
    for source in sorted(input_dir.rglob("*")):
        if not source.is_file() or source.suffix.lower() not in FORMATS:
            continue
        digest = sha256(source)
        if digest in existing:
            other = existing[digest]
            if str(source.resolve()) not in other["source_paths"]:
                other["source_paths"].append(str(source.resolve()))
            continue
        try:
            with Image.open(source) as im:
                im.verify()
            with Image.open(source) as im:
                size = ImageOps.exif_transpose(im).size
        except (UnidentifiedImageError, OSError, ValueError):
            continue
        filename = f"{digest}{source.suffix.lower()}"
        dest = folder / "originals" / filename
        shutil.copyfile(source, dest)
        new = {
            "id": digest[:16],
            "sha256": digest,
            "original": f"originals/{filename}",
            "source_paths": [str(source.resolve())],
            "width": size[0],
            "height": size[1],
            "acquired_at": datetime.now(UTC).isoformat(),
            "edition": "unverified",
            "license": "unknown",
            "processed": None,
        }
        assets.append(new)
        existing[digest] = new
        added += 1
    assets.sort(key=lambda entry: entry["sha256"])
    _write_manifest(folder, assets)
    return added


def _flatten_mode(image: Image.Image) -> Image.Image:
    """Choose a saveable PNG mode: keep alpha, avoid lossy palette-with-transparency casts."""
    if image.mode in {"P", "PA"} and "transparency" in image.info:
        return image.convert("RGBA")
    if "A" in image.getbands():
        return image.convert("RGBA")
    return image.convert("RGB")


def process(folder: Path, crop: list[int] | None = None) -> int:
    """Produce nondestructive normalized PNGs and optional user-defined crops."""
    initialize(folder)
    assets = _read_manifest(folder)
    count = 0
    for asset in assets:
        source = folder / asset["original"]
        if not source.is_file() or sha256(source) != asset["sha256"]:
            raise ValueError(f"Original missing or altered: {source}")
        with Image.open(source) as image:
            image = ImageOps.exif_transpose(image)
            image.seek(0)
            if crop is not None:
                if len(crop) != 4 or not all(isinstance(v, int) for v in crop):
                    raise ValueError("crop must be four integer coordinates [left, top, right, bottom]")
                left, top, right, bottom = crop
                if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
                    raise ValueError("crop outside source image bounds")
                image = image.crop((left, top, right, bottom))
            out = folder / "processed" / f"{asset['id']}.png"
            image = _flatten_mode(image)
            image.save(out, format="PNG")
            asset["processed"] = str(out.relative_to(folder)).replace("\\", "/")
            asset["crop"] = crop
            count += 1
    _write_manifest(folder, assets)
    return count


def report(folder: Path) -> dict:
    """Write reproducible catalog files without embedding absolute paths in the CSV."""
    initialize(folder)
    assets = _read_manifest(folder)
    columns = ("id", "sha256", "original", "processed", "width", "height", "edition", "license")
    with (folder / "metadata" / "source_manifest.csv").open(
        "w", newline="", encoding="utf-8"
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for asset in assets:
            writer.writerow({key: asset.get(key, "") for key in columns})
    summary = {"assets": len(assets), "processed": sum(bool(a.get("processed")) for a in assets)}
    (folder / "metadata" / "report.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return summary


def package(folder: Path) -> Path:
    """Create ZIP of workspace files with stable ordering and no traversal."""
    initialize(folder)
    report(folder)
    target = folder.parent / f"{folder.name}-master-assets.zip"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(folder.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(folder).as_posix()
            archive.write(path, arcname=f"{folder.name}/{relative}")
    return target
