"""Perceptual QA metrics and near-duplicate clustering for ingested originals.

All scores are deterministic heuristics. They are not validated against labelled
real-world galleries yet, so treat thresholds and ranking as tunable defaults and
keep every measurement in the manifest for inspection.
"""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps, ImageStat

from pinball_assets.core import sha256

HASH_SIZE = 8
DUPLICATE_THRESHOLD = 6
SHARPNESS_SIZE = 512
DARK_LIMIT = 8
BRIGHT_LIMIT = 248
QUALITY_SCHEMA_VERSION = 1


def _gray(image: Image.Image) -> Image.Image:
    image = ImageOps.exif_transpose(image)
    if image.mode in {"P", "PA"} and "transparency" in image.info:
        image = image.convert("RGBA")
    return image.convert("L")


def dhash(image: Image.Image, size: int = HASH_SIZE) -> str:
    """Difference hash as hex: adjacent-pixel comparisons on a downscaled grey image."""
    gray = _gray(image).resize((size + 1, size), Image.Resampling.LANCZOS)
    pixels = gray.tobytes()
    bits = 0
    for row in range(size):
        offset = row * (size + 1)
        for col in range(size):
            bits = (bits << 1) | (pixels[offset + col] > pixels[offset + col + 1])
    return format(bits, "x").rjust((size * size + 3) // 4, "0")


def hamming_distance(left: str, right: str) -> int:
    return (int(left, 16) ^ int(right, 16)).bit_count()


def sharpness(image: Image.Image, long_side: int = SHARPNESS_SIZE) -> float:
    """Variance of a Laplacian response on a resized grey image; lower means blurrier."""
    gray = _gray(image)
    longest = max(gray.size)
    if longest != long_side:
        scale = long_side / longest
        size = (max(1, round(gray.width * scale)), max(1, round(gray.height * scale)))
        gray = gray.resize(size, Image.Resampling.LANCZOS)
    edges = gray.filter(ImageFilter.Kernel((3, 3), (0, 1, 0, 1, -4, 1, 0, 1, 0), 1, 128))
    return round(ImageStat.Stat(edges).var[0], 2)


def clipped_fractions(image: Image.Image) -> tuple[float, float]:
    """Share of near-black and near-white pixels; an exposure heuristic, not occlusion detection."""
    histogram = _gray(image).histogram()
    total = sum(histogram)
    if not total:
        return 0.0, 0.0
    dark = sum(histogram[:DARK_LIMIT]) / total
    bright = sum(histogram[BRIGHT_LIMIT:]) / total
    return round(dark, 4), round(bright, 4)


def measure(image: Image.Image) -> dict:
    image = ImageOps.exif_transpose(image)
    dark, bright = clipped_fractions(image)
    return {
        "width": image.width,
        "height": image.height,
        "dhash": dhash(image),
        "sharpness": sharpness(image),
        "dark_clip_fraction": dark,
        "bright_clip_fraction": bright,
    }


def rank_key(entry: dict) -> tuple:
    """Deterministic preference order: sharper, then more pixels, then less clipping."""
    clipped = entry["dark_clip_fraction"] + entry["bright_clip_fraction"]
    return (entry["sharpness"], entry["width"] * entry["height"], -clipped, entry["sha256"])


def cluster(entries: list[dict], threshold: int = DUPLICATE_THRESHOLD) -> list[list[dict]]:
    """Group entries whose difference hash is close to the group's first member."""
    groups: list[list[dict]] = []
    for entry in sorted(entries, key=lambda item: item["sha256"]):
        for group in groups:
            if hamming_distance(entry["dhash"], group[0]["dhash"]) <= threshold:
                group.append(entry)
                break
        else:
            groups.append([entry])
    return groups


def load_assets(folder: Path) -> list[dict]:
    path = folder / "metadata" / "assets.json"
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise TypeError("Invalid asset manifest")
    return data


def analyze(folder: Path, threshold: int = DUPLICATE_THRESHOLD) -> dict:
    """Measure every original, cluster near-duplicates and choose one representative per cluster."""
    entries = []
    for asset in load_assets(folder):
        source = folder / asset["original"]
        if not source.is_file() or sha256(source) != asset["sha256"]:
            raise ValueError(f"Original missing or altered: {source}")
        with Image.open(source) as image:
            image.seek(0)
            metrics = measure(image)
        entries.append({"id": asset["id"], "sha256": asset["sha256"], **metrics})
    clusters = []
    for index, group in enumerate(cluster(entries, threshold), start=1):
        best = max(group, key=rank_key)
        cluster_id = f"c{index:03d}"
        for entry in group:
            entry["cluster"] = cluster_id
            entry["duplicate_count"] = len(group)
            entry["representative"] = entry["id"] == best["id"]
        clusters.append({
            "cluster": cluster_id,
            "representative": best["id"],
            "members": [entry["id"] for entry in group],
            "width": best["width"],
            "height": best["height"],
        })
    summary = {
        "assets": len(entries),
        "clusters": len(clusters),
        "near_duplicate_assets": sum(1 for e in entries if e["duplicate_count"] > 1),
        "representatives": len(clusters),
    }
    return {
        "schema_version": QUALITY_SCHEMA_VERSION,
        "machine": {"id": folder.name},
        "threshold": threshold,
        "summary": summary,
        "clusters": clusters,
        "assets": sorted(entries, key=lambda item: item["sha256"]),
    }


def write_quality(folder: Path, result: dict) -> Path:
    target = folder / "metadata" / "quality.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(target)
    return target
