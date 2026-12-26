"""Automatic playfield boundary proposals (Phase 4) using OpenCV.

The detector proposes a quadrilateral and a confidence score from image edges,
contours and line fits; it never decides that an image is rectified. Callers
(``rectify`` auto mode and the ``detect`` command) apply an operator-visible
confidence threshold and record the proposal, confidence, method and measured
edge support in workspace metadata. Every corner comes from detected edges;
nothing is synthesised or filled in.
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from pinball_assets.core import sha256

DETECTION_SCHEMA_VERSION = 1
DEFAULT_CONFIDENCE_THRESHOLD = 0.6
MAX_WORKING_SIDE = 1024
MIN_AREA_FRACTION = 0.15
MAX_AREA_FRACTION = 0.97
ASPECT_RANGE = (1.05, 2.8)
CANNY_SIGMA = 0.33
EDGE_TOLERANCE_PX = 2.5
MAX_CONTOURS = 40
APPROX_FACTORS = (0.02, 0.03, 0.04, 0.05, 0.06)
MIN_SIDE_POINTS = 5
REFINE_TOLERANCE_PX = 3.0


def _working_array(image: Image.Image) -> tuple[np.ndarray, float]:
    """RGB array of the EXIF-transposed image scaled to MAX_WORKING_SIDE plus the scale."""
    picture = ImageOps.exif_transpose(image).convert("RGB")
    longest = max(picture.size)
    scale = min(1.0, MAX_WORKING_SIDE / longest)
    if scale < 1.0:
        size = (max(1, round(picture.width * scale)), max(1, round(picture.height * scale)))
        picture = picture.resize(size, Image.Resampling.LANCZOS)
    return np.asarray(picture), scale


def _edge_map(gray: np.ndarray) -> np.ndarray:
    blurred = cv2.bilateralFilter(gray, 9, 75, 75)
    median = float(np.median(blurred))
    lower = int(max(0, (1.0 - CANNY_SIGMA) * median))
    upper = int(min(255, (1.0 + CANNY_SIGMA) * median))
    edges = cv2.Canny(blurred, lower, upper)
    kernel = np.ones((3, 3), np.uint8)
    edges = cv2.dilate(edges, kernel, iterations=1)
    return cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel, iterations=2)


def _order_corners(points: np.ndarray) -> np.ndarray:
    """Clockwise order starting at the top-left-most corner (min x + y)."""
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 2)
    center = pts.mean(axis=0)
    angles = np.arctan2(pts[:, 1] - center[1], pts[:, 0] - center[0])
    ordered = pts[np.argsort(angles, kind="stable")]
    start = int(np.argmin(ordered.sum(axis=1)))
    return np.roll(ordered, -start, axis=0)


def _quad_metrics(points: np.ndarray, image_area: float) -> tuple[float, float, float]:
    area = float(cv2.contourArea(points.astype(np.float32)))
    fraction = area / image_area if image_area else 0.0
    sides = sorted(float(np.linalg.norm(points[(index + 1) % 4] - points[index]))
                   for index in range(4))
    short = sides[0] + sides[1]
    aspect = (sides[2] + sides[3]) / short if short > 0 else 0.0
    return area, fraction, aspect


def _edge_support(points: np.ndarray, distance: np.ndarray,
                  tolerance: float = EDGE_TOLERANCE_PX, samples: int = 24) -> float:
    """Share of sampled quad-perimeter points lying within ``tolerance`` of an edge pixel."""
    height, width = distance.shape
    hits = total = 0
    for index in range(4):
        start = points[index]
        end = points[(index + 1) % 4]
        for step in range(1, samples):
            ratio = step / samples
            x = round(start[0] + (end[0] - start[0]) * ratio)
            y = round(start[1] + (end[1] - start[1]) * ratio)
            if not (0 <= x < width and 0 <= y < height):
                continue
            total += 1
            if distance[y, x] <= tolerance:
                hits += 1
    return hits / total if total else 0.0


def _confidence(support: float, fraction: float, aspect: float) -> float:
    if 0.2 <= fraction <= 0.9:
        area_score = 1.0
    elif fraction < 0.2:
        area_score = max(0.0, (fraction - MIN_AREA_FRACTION) / (0.2 - MIN_AREA_FRACTION))
    else:
        area_score = max(0.0, (1.0 - fraction) / (1.0 - 0.9))
    if ASPECT_RANGE[0] <= aspect <= ASPECT_RANGE[1]:
        aspect_score = 1.0
    elif aspect < ASPECT_RANGE[0]:
        aspect_score = max(0.0, (aspect - 1.0) / (ASPECT_RANGE[0] - 1.0))
    else:
        aspect_score = max(0.0, (3.2 - aspect) / (3.2 - ASPECT_RANGE[1]))
    return 0.5 * support + 0.3 * area_score + 0.2 * aspect_score
def _intersect(first: tuple, second: tuple) -> tuple[float, float] | None:
    ax, ay, apx, apy = first
    bx, by, bpx, bpy = second
    det = ax * by - ay * bx
    if abs(det) < 1e-9:
        return None
    dx, dy = bpx - apx, bpy - apy
    t = (dx * by - dy * bx) / det
    return apx + t * ax, apy + t * ay


def _refine(points: np.ndarray, contour: np.ndarray, scale: float) -> np.ndarray:
    """Refine quad corners by fitting lines to the supporting contour points."""
    contour_points = contour.reshape(-1, 2).astype(np.float64)
    lines = []
    for index in range(4):
        start = points[index]
        end = points[(index + 1) % 4]
        vector = end - start
        length = float(np.linalg.norm(vector))
        if length <= 0:
            return points
        unit = vector / length
        relative = contour_points - start
        along = relative @ unit
        across = np.abs(relative[:, 0] * unit[1] - relative[:, 1] * unit[0])
        near = contour_points[(across <= REFINE_TOLERANCE_PX)
                              & (along >= 0.1 * length) & (along <= 0.9 * length)]
        if len(near) < MIN_SIDE_POINTS:
            return points
        fitted = cv2.fitLine(near.astype(np.float32), cv2.DIST_L2, 0, 0.01, 0.01)
        vx, vy, x0, y0 = (float(value) for value in np.asarray(fitted).reshape(-1))
        lines.append((vx, vy, x0, y0))
    refined = []
    for index in range(4):
        corner = _intersect(lines[index - 1], lines[index])
        if corner is None:
            return points
        refined.append(corner)
    refined_points = np.asarray(refined, dtype=np.float64)
    deviation = float(np.max(np.linalg.norm(refined_points - points, axis=1)))
    original_area = float(cv2.contourArea(points.astype(np.float32)))
    refined_area = float(cv2.contourArea(refined_points.astype(np.float32)))
    if deviation > max(8.0, 0.05 * scale * MAX_WORKING_SIDE):
        return points
    if original_area <= 0 or not 0.8 <= refined_area / original_area <= 1.25:
        return points
    if not cv2.isContourConvex(refined_points.astype(np.float32).reshape(-1, 1, 2)):
        return points
    return refined_points


def detect_playfield(image: Image.Image, *, min_area_fraction: float = MIN_AREA_FRACTION,
                     max_area_fraction: float = MAX_AREA_FRACTION) -> dict:
    """Propose a playfield quadrilateral with a confidence score in [0, 1]."""
    rgb, scale = _working_array(image)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    edges = _edge_map(gray)
    distance = cv2.distanceTransform(255 - edges, cv2.DIST_L2, 3)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    image_area = float(gray.shape[0] * gray.shape[1])
    ordered_contours = sorted(contours, key=cv2.contourArea, reverse=True)[:MAX_CONTOURS]
    best: dict | None = None
    candidates = 0
    for contour in ordered_contours:
        area = float(cv2.contourArea(contour))
        if area < min_area_fraction * image_area or area > max_area_fraction * image_area:
            continue
        perimeter = float(cv2.arcLength(contour, True))
        if perimeter <= 0:
            continue
        approx = None
        for factor in APPROX_FACTORS:
            candidate = cv2.approxPolyDP(contour, factor * perimeter, True)
            if len(candidate) == 4 and cv2.isContourConvex(candidate):
                approx = candidate.reshape(4, 2).astype(np.float64)
                break
        if approx is None:
            continue
        candidates += 1
        ordered = _order_corners(approx)
        quad_area, fraction, aspect = _quad_metrics(ordered, image_area)
        if not min_area_fraction <= fraction <= max_area_fraction:
            continue
        support = _edge_support(ordered, distance)
        confidence = _confidence(support, fraction, aspect)
        refined = _refine(ordered, contour, scale)
        if best is None or (confidence, quad_area) > (best["confidence"], best["area"]):
            best = {"corners": refined, "confidence": confidence, "area": quad_area,
                    "area_fraction": fraction, "aspect": aspect, "support": support}
    if best is None:
        return {"corners": None, "confidence": 0.0, "method": "none", "candidates": candidates,
                "area_fraction": 0.0, "aspect_ratio": 0.0, "edge_support": 0.0}
    corners = [[round(float(x) / scale, 2), round(float(y) / scale, 2)]
               for x, y in best["corners"]]
    return {
        "corners": corners,
        "confidence": round(best["confidence"], 3),
        "method": "contour-quad",
        "candidates": candidates,
        "area_fraction": round(best["area_fraction"], 4),
        "aspect_ratio": round(best["aspect"], 3),
        "edge_support": round(best["support"], 3),
    }
def detect_workspace(folder: Path, *, asset: str | None = None,
                     threshold: float = DEFAULT_CONFIDENCE_THRESHOLD) -> dict:
    """Run detection over the workspace originals and summarise the proposals."""
    if (isinstance(threshold, bool) or not isinstance(threshold, (int, float))
            or not 0.0 <= float(threshold) <= 1.0):
        raise ValueError("threshold must be a number between 0 and 1")
    threshold = float(threshold)
    manifest = folder / "metadata" / "assets.json"
    assets = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else []
    records = []
    for entry in assets:
        record = {"id": entry["id"], "sha256": entry["sha256"]}
        if asset and entry["id"] != asset:
            records.append({**record, "status": "skipped", "reason": "not selected"})
            continue
        source = folder / entry["original"]
        if not source.is_file() or sha256(source) != entry["sha256"]:
            raise ValueError(f"Original missing or altered: {source}")
        with Image.open(source) as image:
            image.seek(0)
            detection = detect_playfield(image)
        confident = (detection["corners"] is not None
                     and detection["confidence"] >= threshold)
        records.append({
            **record,
            "status": "detected" if confident else "uncertain",
            **detection,
        })
    summary = {
        "assets": len(records),
        "detected": sum(1 for record in records if record["status"] == "detected"),
        "uncertain": sum(1 for record in records if record["status"] == "uncertain"),
        "skipped": sum(1 for record in records if record["status"] == "skipped"),
    }
    return {
        "schema_version": DETECTION_SCHEMA_VERSION,
        "machine": {"id": folder.name},
        "threshold": threshold,
        "summary": summary,
        "assets": sorted(records, key=lambda item: item["sha256"]),
    }


def write_detection(folder: Path, result: dict) -> Path:
    target = folder / "metadata" / "detection.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(target)
    return target


