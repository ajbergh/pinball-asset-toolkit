"""Edition-aware component regions from operator annotations.

No artwork is invented: every exported part is a crop of an ingested asset that the
operator outlined. The only score is outline-edge alignment, a heuristic that is not
validated against labelled part masks.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps, ImageStat

from pinball_assets.core import flatten_mode, sha256

PARTS_SCHEMA_VERSION = 1
TAXONOMY = {
    "ramp": "Ramps (wireform or plastic)",
    "plastic": "Playfield plastics",
    "insert": "Playfield inserts",
    "flipper": "Flippers",
    "cannon": "Cannon assembly",
    "bell": "Bell assembly",
    "train": "Train assembly",
    "tnt": "TNT assembly",
    "wiring": "Wiring harnesses",
    "playfield": "Playfield surface",
    "backglass": "Backglass or translite",
    "cabinet": "Cabinet artwork",
    "other": "Other or unclassified",
}
REVIEW_STATES = {"unreviewed", "accepted", "rejected"}
SOURCE_KINDS = {"original", "rectified"}
EDGE_STEP = 1.0


def polygon_area(points) -> float:
    total = 0.0
    for index, (x1, y1) in enumerate(points):
        x2, y2 = points[(index + 1) % len(points)]
        total += x1 * y2 - x2 * y1
    return abs(total) / 2


def validate_region(region: dict, image_size: tuple[int, int] | None = None) -> list[list[float]]:
    if not isinstance(region, dict):
        raise TypeError("Each component region must be an object")
    category = region.get("category")
    if category not in TAXONOMY:
        raise ValueError(f"Unknown component category: {category}")
    points = region.get("polygon")
    if not isinstance(points, list) or len(points) < 3:
        raise ValueError("A region polygon needs at least three points")
    corners = []
    for point in points:
        if len(point) != 2 or not all(isinstance(v, (int, float)) for v in point):
            raise ValueError("Region polygons use numeric pixel coordinates")
        corners.append([float(point[0]), float(point[1])])
    if polygon_area(corners) <= 0:
        raise ValueError("Region polygon has no area")
    if image_size is not None:
        width, height = image_size
        if any(not (0 <= x <= width and 0 <= y <= height) for x, y in corners):
            raise ValueError("Region polygon extends outside the image")
    if region.get("review", "unreviewed") not in REVIEW_STATES:
        raise ValueError("review must be unreviewed, accepted or rejected")
    if region.get("source", "original") not in SOURCE_KINDS:
        raise ValueError("source must be original or rectified")
    return corners


def _boundary_points(points, step: float = EDGE_STEP):
    sampled = []
    for index, (x1, y1) in enumerate(points):
        x2, y2 = points[(index + 1) % len(points)]
        length = math.dist((x1, y1), (x2, y2))
        if not length:
            continue
        count = max(1, int(length / step))
        for part in range(count):
            ratio = part / count
            sampled.append((round(x1 + (x2 - x1) * ratio), round(y1 + (y2 - y1) * ratio)))
    return sampled


def outline_edge_score(image: Image.Image, mask: Image.Image, points) -> float:
    """Heuristic 0..1 score for how strongly the outline follows image edges.

    Mean edge response along the polygon boundary relative to the mean response
    inside it. High values mean the outline sits on visible edges; this is not a
    validated segmentation quality measure.
    """
    edges = image.convert("L").filter(ImageFilter.FIND_EDGES)
    interior = ImageStat.Stat(edges, mask=mask).mean[0]
    samples = _boundary_points(points)
    if not samples:
        return 0.0
    width, height = edges.size
    values = [
        edges.getpixel((min(max(x, 0), width - 1), min(max(y, 0), height - 1)))
        for x, y in samples
    ]
    boundary = sum(values) / len(values)
    total = boundary + interior
    return round(boundary / total, 4) if total > 0 else 0.0


def _source_image(folder: Path, asset: dict, kind: str) -> Image.Image:
    if kind == "rectified":
        path = folder / "rectified" / f"{asset['id']}.png"
        if not path.is_file():
            raise ValueError("source 'rectified' requires a rectified image for this asset")
        with Image.open(path) as image:
            return image.convert("RGB")
    path = folder / asset["original"]
    if not path.is_file() or sha256(path) != asset["sha256"]:
        raise ValueError(f"Original missing or altered: {path}")
    with Image.open(path) as image:
        image.seek(0)
        return ImageOps.exif_transpose(image)


def export_parts(folder: Path, spec: dict, machine: dict) -> dict:
    """Export operator-annotated component regions as tight crops with optional masks."""
    if not isinstance(spec, dict):
        raise TypeError("components section must be an object")
    regions = spec.get("regions", [])
    if not isinstance(regions, list):
        raise TypeError("components.regions must be a list")
    editions = {entry["key"]: entry.get("editions")
                for entry in spec.get("taxonomy", []) if isinstance(entry, dict)}
    manifest = folder / "metadata" / "assets.json"
    assets = {asset["id"]: asset for asset in
              json.loads(manifest.read_text(encoding="utf-8"))} if manifest.exists() else {}
    machine_editions = set(machine.get("editions", []))
    output_root = folder / "parts"
    output_root.mkdir(parents=True, exist_ok=True)
    counters: dict[str, int] = {}
    records = []
    for region in regions:
        asset_id = region.get("asset")
        if asset_id not in assets:
            raise ValueError(f"Region references an unknown asset: {asset_id}")
        asset = assets[asset_id]
        kind = region.get("source", "original")
        image = _source_image(folder, asset, kind)
        corners = validate_region(region, image.size)
        edition = region.get("edition", "unverified")
        if edition != "unverified" and edition not in machine_editions:
            raise ValueError(f"Unknown machine edition for region: {edition}")
        declared = editions.get(region["category"])
        applicability = "declared" if declared and edition in declared else "unverified"
        mask = Image.new("L", image.size, 0)
        ImageDraw.Draw(mask).polygon([tuple(point) for point in corners], fill=255)
        box = mask.getbbox()
        score = outline_edge_score(image, mask, corners)
        transparent = bool(region.get("transparent"))
        record = {
            "asset": asset_id,
            "category": region["category"],
            "label": region.get("label"),
            "edition": edition,
            "applicability": applicability,
            "review": region.get("review", "unreviewed"),
            "source": kind,
            "transparent": transparent,
            "polygon": corners,
            "bounding_box": list(box) if box else None,
            "quality": {"kind": "outline-edge-heuristic", "score": score},
        }
        if record["review"] == "rejected" or box is None:
            records.append({**record, "status": "rejected", "output": None})
            continue
        crop = image.crop(box)
        if transparent:
            crop = crop.convert("RGBA")
            crop.putalpha(mask.crop(box))
        else:
            crop = flatten_mode(crop)
        counters[asset_id] = counters.get(asset_id, 0) + 1
        directory = output_root / asset_id
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{region['category']}-{counters[asset_id]:02d}.png"
        crop.save(path, format="PNG")
        records.append({**record, "status": "exported",
                        "output": f"parts/{asset_id}/{path.name}"})
    taxonomy = [
        {"key": key, "label": label, "editions": editions.get(key)}
        for key, label in TAXONOMY.items()
    ]
    summary = {
        "regions": len(records),
        "exported": sum(1 for r in records if r["status"] == "exported"),
        "rejected": sum(1 for r in records if r["status"] == "rejected"),
        "unverified": sum(1 for r in records if r["applicability"] == "unverified"),
        "transparent": sum(1 for r in records if r["transparent"] and r["output"]),
    }
    return {
        "schema_version": PARTS_SCHEMA_VERSION,
        "machine": {"id": folder.name},
        "taxonomy": taxonomy,
        "summary": summary,
        "regions": records,
    }


def write_parts(folder: Path, result: dict) -> Path:
    target = folder / "metadata" / "parts.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(target)
    return target

