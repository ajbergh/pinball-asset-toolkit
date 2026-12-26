"""Landmark rectification: homography math and workspace application.

Operator-supplied corner landmarks are the default. Automatic boundary proposals
come from ``detect.py`` (OpenCV) and are only used when the caller opts into
``auto: true`` with a confidence threshold; uncertain images stay unrectified
and are recorded as skipped or refused.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from PIL import Image, ImageOps

from pinball_assets.core import sha256
from pinball_assets.detect import DEFAULT_CONFIDENCE_THRESHOLD, detect_playfield

RECTIFY_SCHEMA_VERSION = 1
MIN_QUAD_AREA_FRACTION = 0.05
TOLERANCE = 1e-12


def _solve(rows: list[list[float]], values: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting for a small dense system."""
    size = len(values)
    matrix = [list(map(float, rows[i])) + [float(values[i])] for i in range(size)]
    for col in range(size):
        pivot = max(range(col, size), key=lambda row: abs(matrix[row][col]))
        if abs(matrix[pivot][col]) < TOLERANCE:
            raise ValueError("Landmarks are degenerate")
        matrix[col], matrix[pivot] = matrix[pivot], matrix[col]
        for row in range(size):
            if row == col:
                continue
            factor = matrix[row][col] / matrix[col][col]
            if factor:
                for index in range(col, size + 1):
                    matrix[row][index] -= factor * matrix[col][index]
    return [matrix[row][size] / matrix[row][row] for row in range(size)]


def solve_homography(source, target, strict: bool = True):
    """Solve the 3x3 homography taking ``source`` landmark points onto ``target``."""
    if len(source) != 4 or len(target) != 4:
        raise ValueError("Exactly four landmark correspondences are required")
    rows: list[list[float]] = []
    values: list[float] = []
    for (u, v), (x, y) in zip(source, target, strict=strict):
        rows.append([u, v, 1, 0, 0, 0, -u * x, -v * x])
        values.append(x)
        rows.append([0, 0, 0, u, v, 1, -u * y, -v * y])
        values.append(y)
    h = _solve(rows, values)
    return ((h[0], h[1], h[2]), (h[3], h[4], h[5]), (h[6], h[7], 1.0))


def invert_homography(matrix):
    (a, b, c), (d, e, f), (g, h, i) = matrix
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(det) < TOLERANCE:
        raise ValueError("Homography is singular")
    return (
        ((e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det),
        ((f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det),
        ((d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det),
    )


def project(matrix, point) -> tuple[float, float]:
    """Apply a 3x3 homography to a point."""
    x, y = point
    (a, b, c), (d, e, f), (g, h, i) = matrix
    weight = g * x + h * y + i
    if abs(weight) < TOLERANCE:
        raise ValueError("Point projects to infinity")
    return ((a * x + b * y + c) / weight, (d * x + e * y + f) / weight)


def perspective_coefficients(matrix) -> tuple[float, ...]:
    """Pillow output-to-input coefficients for warping the inverse mapping."""
    (a, b, c), (d, e, f), (g, h, i) = invert_homography(matrix)
    return (a / i, b / i, c / i, d / i, e / i, f / i, g / i, h / i)


def max_reprojection_error(matrix, source, target) -> float:
    return max(
        math.dist(project(matrix, point), expected)
        for point, expected in zip(source, target, strict=True)
    )


def _cross(origin, first, second) -> float:
    return ((first[0] - origin[0]) * (second[1] - origin[1])
            - (first[1] - origin[1]) * (second[0] - origin[0]))


def quadrilateral_area(points) -> float:
    total = 0.0
    for index, (x1, y1) in enumerate(points):
        x2, y2 = points[(index + 1) % len(points)]
        total += x1 * y2 - x2 * y1
    return abs(total) / 2


def validate_quad(points, image_size=None) -> None:
    """Reject duplicate, collinear, out-of-bounds, self-intersecting or tiny quads."""
    if len(points) != 4:
        raise ValueError("Exactly four corner landmarks are required")
    corners = []
    for point in points:
        if len(point) != 2 or not all(isinstance(v, (int, float)) for v in point):
            raise ValueError("Landmarks must be numeric pixel coordinates")
        corners.append((float(point[0]), float(point[1])))
    if image_size is not None:
        width, height = image_size
        if any(not (0 <= x <= width and 0 <= y <= height) for x, y in corners):
            raise ValueError("Landmark outside the image")
    signs = [
        _cross(corners[i], corners[(i + 1) % 4], corners[(i + 2) % 4]) for i in range(4)
    ]
    if any(abs(sign) < 1e-9 for sign in signs):
        raise ValueError("Landmarks are collinear or duplicated")
    if not (all(sign > 0 for sign in signs) or all(sign < 0 for sign in signs)):
        raise ValueError("Landmarks must form a convex quadrilateral in order")
    if image_size is not None:
        width, height = image_size
        if quadrilateral_area(corners) < MIN_QUAD_AREA_FRACTION * width * height:
            raise ValueError("Landmark quad is too small relative to the image")


def target_rectangle(target_size) -> list[tuple[float, float]]:
    width, height = target_size
    return [(0.0, 0.0), (float(width), 0.0), (float(width), float(height)),
            (0.0, float(height))]


def rectify_image(image: Image.Image, corners, target_size):
    """Warp the landmark quad onto an axis-aligned rectangle; returns (image, matrix)."""
    validate_quad(corners, image.size)
    width, height = (int(value) for value in target_size)
    if width < 1 or height < 1:
        raise ValueError("Target size must be positive")
    matrix = solve_homography(corners, target_rectangle((width, height)))
    warped = image.transform(
        (width, height), Image.Transform.PERSPECTIVE, perspective_coefficients(matrix),
        resample=Image.Resampling.BICUBIC,
    )
    return warped, matrix


def _normalise_corners(spec) -> list[list[float]]:
    corners = spec.get("corners")
    if not isinstance(corners, list) or len(corners) != 4:
        raise ValueError("processing.rectify requires four corner landmarks")
    return [[float(point[0]), float(point[1])] for point in corners]


def _target_size(spec) -> list[int]:
    size = spec.get("target_size")
    if (not isinstance(size, list) or len(size) != 2
            or not all(isinstance(value, int) and value > 0 for value in size)):
        raise ValueError("processing.rectify requires target_size [width, height]")
    return list(size)


def rectify(folder: Path, spec: dict) -> dict:
    """Rectify with operator corners or auto-detected landmarks (``auto: true``)."""
    auto = bool(spec.get("auto", False))
    if auto and spec.get("corners") is not None:
        raise ValueError("processing.rectify cannot combine auto detection with manual corners")
    corners = None if auto else _normalise_corners(spec)
    target_size = _target_size(spec)
    threshold = DEFAULT_CONFIDENCE_THRESHOLD
    if auto:
        raw = spec.get("confidence_threshold", DEFAULT_CONFIDENCE_THRESHOLD)
        if (isinstance(raw, bool) or not isinstance(raw, (int, float))
                or not 0.0 <= float(raw) <= 1.0):
            raise ValueError("confidence_threshold must be a number between 0 and 1")
        threshold = float(raw)
    selector = spec.get("asset")
    manifest = folder / "metadata" / "assets.json"
    assets = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else []
    output_dir = folder / "rectified"
    output_dir.mkdir(parents=True, exist_ok=True)
    records = []
    for asset in assets:
        record = {"id": asset["id"], "sha256": asset["sha256"]}
        if selector and asset["id"] != selector:
            records.append({**record, "status": "skipped", "reason": "not selected"})
            continue
        source = folder / asset["original"]
        if not source.is_file() or sha256(source) != asset["sha256"]:
            raise ValueError(f"Original missing or altered: {source}")
        detection = None
        with Image.open(source) as image:
            image.seek(0)
            image = ImageOps.exif_transpose(image)
            if auto:
                detection = detect_playfield(image)
                if detection["corners"] is None or detection["confidence"] < threshold:
                    records.append({
                        **record,
                        "status": "refused",
                        "reason": (f"auto detection confidence {detection['confidence']} "
                                   f"below threshold {threshold}"),
                        "landmarks_source": "auto",
                        "confidence": detection["confidence"],
                    })
                    continue
                corners = detection["corners"]
            try:
                warped, matrix = rectify_image(image, corners, target_size)
            except ValueError as exc:
                refusal = {**record, "status": "refused", "reason": str(exc)}
                if detection is not None:
                    refusal["landmarks_source"] = "auto"
                    refusal["confidence"] = detection["confidence"]
                records.append(refusal)
                continue
            error = max_reprojection_error(matrix, corners, target_rectangle(target_size))
            path = output_dir / f"{asset['id']}.png"
            warped.save(path, format="PNG")
        entry = {
            **record,
            "status": "rectified",
            "output": f"rectified/{path.name}",
            "landmarks": corners,
            "target_size": target_size,
            "matrix": [[round(value, 9) for value in row] for row in matrix],
            "reprojection_error_px": round(error, 9),
            "landmarks_source": "auto" if auto else "operator",
        }
        if detection is not None:
            entry["confidence"] = detection["confidence"]
            entry["detection_method"] = detection["method"]
        records.append(entry)
    summary = {
        "assets": len(records),
        "rectified": sum(1 for r in records if r["status"] == "rectified"),
        "skipped": sum(1 for r in records if r["status"] == "skipped"),
        "refused": sum(1 for r in records if r["status"] == "refused"),
    }
    result = {
        "schema_version": RECTIFY_SCHEMA_VERSION,
        "machine": {"id": folder.name},
        "mode": "auto" if auto else "manual",
        "landmarks": None if auto else corners,
        "target_size": target_size,
        "summary": summary,
        "assets": sorted(records, key=lambda item: item["sha256"]),
    }
    if auto:
        result["confidence_threshold"] = threshold
    return result


def write_rectification(folder: Path, result: dict) -> Path:
    target = folder / "metadata" / "rectification.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(target)
    return target


def multiply(left, right):
    """Compose two 3x3 homographies (apply ``right`` first, then ``left``)."""
    return tuple(
        tuple(sum(left[row][k] * right[k][col] for k in range(3)) for col in range(3))
        for row in range(3)
    )
