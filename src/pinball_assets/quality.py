"""Perceptual QA metrics and near-duplicate clustering for ingested originals.

All scores are deterministic heuristics. They are not validated against labelled
real-world galleries yet, so treat thresholds and ranking as tunable defaults and
keep every measurement in the manifest for inspection.
"""

from __future__ import annotations

import json
import math
from itertools import combinations
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageOps, ImageStat

from pinball_assets.core import sha256

HASH_SIZE = 8
DUPLICATE_THRESHOLD = 6
CONTENT_CORRELATION_THRESHOLD = 0.985
CONTENT_THUMB_SIZE = 32
MERGE_REASON_DHASH = "difference-hash+content-correlation"
MERGE_REASON_CONTENT = "content-correlation"
MERGE_REASON_MIXED = "mixed"
MERGE_REASON_SINGLETON = "singleton"
MERGE_REASON_REPRESENTATIVE = "representative"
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


def content_thumbnail(image: Image.Image, size: int = CONTENT_THUMB_SIZE) -> list[float]:
    """Zero-mean unit-norm grey thumbnail after removing background/border padding.

    Transparent images are cropped to their alpha bounding box and composited over
    white; images with a single-colour border (for example dealer product renders on
    white) are cropped to the non-background bounding box. Trimming makes rescaled
    copies from different sites comparable even when their margins or aspect ratio
    differ, without relying on filenames or source hosts.
    """
    image = ImageOps.exif_transpose(image)
    if image.mode in {"P", "PA"} and "transparency" in image.info:
        image = image.convert("RGBA")
    if "A" in image.getbands():
        bbox = image.getchannel("A").point(lambda value: 255 if value > 8 else 0).getbbox()
        if bbox:
            image = image.crop(bbox)
        rgba = image.convert("RGBA")
        canvas = Image.new("RGB", rgba.size, (255, 255, 255))
        canvas.paste(rgba, mask=rgba.getchannel("A"))
        image = canvas
    else:
        image = image.convert("RGB")
        width, height = image.size
        corners = (image.getpixel((0, 0)), image.getpixel((width - 1, 0)),
                   image.getpixel((0, height - 1)), image.getpixel((width - 1, height - 1)))
        if all(max(abs(a - b) for a, b in zip(corner, corners[0])) <= 8 for corner in corners):
            background = Image.new("RGB", image.size, corners[0])
            difference = ImageChops.difference(image, background).convert("L")
            bbox = difference.point(lambda value: 255 if value > 12 else 0).getbbox()
            if bbox and bbox[2] - bbox[0] > 20 and bbox[3] - bbox[1] > 20:
                image = image.crop(bbox)
    gray = image.convert("L").resize((size, size), Image.Resampling.LANCZOS)
    pixels = gray.tobytes()
    mean = sum(pixels) / len(pixels)
    centered = [value - mean for value in pixels]
    norm = math.sqrt(sum(value * value for value in centered))
    return centered if norm == 0 else [value / norm for value in centered]


def content_correlation(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right))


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
    """Deterministic preference order: more pixels, then sharper, then less clipping.

    Resolution leads because the sharpness score is computed on a fixed 512 px grey
    image: a small JPEG copy can score higher than the full-resolution original it
    was derived from (measured on the Fallout dealer-vs-Stern duplicate clusters),
    which would pick the lower-resolution source as the cluster representative.
    """
    clipped = entry["dark_clip_fraction"] + entry["bright_clip_fraction"]
    return (entry["width"] * entry["height"], entry["sharpness"], -clipped, entry["sha256"])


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
    """Measure every original, cluster near-duplicates and choose one representative per cluster.

    Every merge is verified by content-thumbnail correlation (>= CONTENT_CORRELATION_THRESHOLD
    after trimming background padding and compositing transparency over white): a difference-hash
    match alone is never enough. Entries are visited best-first (rank_key descending); each
    unassigned entry becomes a representative and absorbs every remaining entry whose content
    thumbnail correlates with it. Each member records the merge reason, its dHash distance and
    its correlation score to the representative; a pair that matches the dHash threshold but
    fails content correlation stays separate and is counted in ``dhash_content_rejections``.
    """
    entries = []
    thumbnails = {}
    for asset in sorted(load_assets(folder), key=lambda item: item["sha256"]):
        source = folder / asset["original"]
        if not source.is_file() or sha256(source) != asset["sha256"]:
            raise ValueError(f"Original missing or altered: {source}")
        with Image.open(source) as image:
            image.seek(0)
            metrics = measure(image)
            thumbnails[asset["id"]] = content_thumbnail(image)
        entries.append({"id": asset["id"], "sha256": asset["sha256"], **metrics})
    distances: dict[tuple[int, int], int] = {}
    correlations: dict[tuple[int, int], float] = {}
    rejections: list[dict] = []
    for left, right in combinations(range(len(entries)), 2):
        distance = hamming_distance(entries[left]["dhash"], entries[right]["dhash"])
        correlation = content_correlation(thumbnails[entries[left]["id"]],
                                          thumbnails[entries[right]["id"]])
        distances[(left, right)] = distance
        correlations[(left, right)] = correlation
        if distance <= threshold and correlation < CONTENT_CORRELATION_THRESHOLD:
            rejections.append({
                "left": entries[left]["id"], "left_sha256": entries[left]["sha256"],
                "right": entries[right]["id"], "right_sha256": entries[right]["sha256"],
                "dhash_distance": distance,
                "content_correlation": round(correlation, 6),
            })

    def pair_stats(left: int, right: int) -> tuple[int, float]:
        key = (left, right) if left < right else (right, left)
        return distances[key], correlations[key]

    order = sorted(range(len(entries)), key=lambda index: rank_key(entries[index]), reverse=True)
    assigned: set[int] = set()
    raw_groups: list[tuple[int, list[int], list[dict]]] = []
    for index in order:
        if index in assigned:
            continue
        representative = entries[index]
        assigned.add(index)
        members = [index]
        evidence = [{
            "id": representative["id"], "sha256": representative["sha256"],
            "role": "representative", "dhash_distance": 0,
            "content_correlation": 1.0, "merge_reason": MERGE_REASON_REPRESENTATIVE,
        }]
        for other in order:
            if other in assigned:
                continue
            distance, correlation = pair_stats(index, other)
            if correlation < CONTENT_CORRELATION_THRESHOLD:
                continue
            assigned.add(other)
            member = entries[other]
            reason = (MERGE_REASON_DHASH if distance <= threshold
                      else MERGE_REASON_CONTENT)
            evidence.append({
                "id": member["id"], "sha256": member["sha256"], "role": "member",
                "dhash_distance": distance,
                "content_correlation": round(correlation, 6), "merge_reason": reason,
            })
            members.append(other)
        raw_groups.append((index, members, evidence))
    raw_groups.sort(key=lambda group: entries[group[0]]["sha256"])

    clusters = []
    by_id = {entry["id"]: entry for entry in entries}
    for number, (representative_index, member_indices, evidence) in enumerate(raw_groups, start=1):
        cluster_id = f"c{number:03d}"
        best = entries[representative_index]
        evidence.sort(key=lambda item: item["sha256"])
        members = [item["id"] for item in evidence]
        member_reasons = {item["merge_reason"] for item in evidence if item["role"] == "member"}
        if not member_reasons:
            merge_reason = MERGE_REASON_SINGLETON
        elif member_reasons == {MERGE_REASON_DHASH}:
            merge_reason = MERGE_REASON_DHASH
        elif member_reasons == {MERGE_REASON_CONTENT}:
            merge_reason = MERGE_REASON_CONTENT
        else:
            merge_reason = MERGE_REASON_MIXED
        minimum = min(item["content_correlation"] for item in evidence)
        for item in evidence:
            entry = by_id[item["id"]]
            entry["cluster"] = cluster_id
            entry["duplicate_count"] = len(evidence)
            entry["representative"] = item["role"] == "representative"
            entry["merge_reason"] = item["merge_reason"]
            entry["dhash_distance"] = item["dhash_distance"]
            entry["content_correlation"] = item["content_correlation"]
        clusters.append({
            "cluster": cluster_id,
            "representative": best["id"],
            "members": members,
            "width": best["width"],
            "height": best["height"],
            "merge_reason": merge_reason,
            "min_content_correlation": round(minimum, 6),
            "evidence": evidence,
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
        "content_correlation_threshold": CONTENT_CORRELATION_THRESHOLD,
        "dhash_content_rejections": len(rejections),
        "dhash_rejected_pairs": rejections,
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
