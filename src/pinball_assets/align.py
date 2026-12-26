"""Multi-photo alignment proposals (Phase 6) using ORB features and RANSAC homography.

Given a reference asset and the other images in a workspace, this module matches
ORB keypoints, estimates a homography from each image onto the reference frame
with RANSAC and records matches, inliers, ratio, matrix, reprojection error and a
confidence score. Accepted pairs are warped into the reference frame as RGBA PNGs
whose uncovered pixels stay transparent: nothing is blended, filled or
synthesised, and originals are never modified.
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from pinball_assets.core import sha256

ALIGNMENT_SCHEMA_VERSION = 1
ORB_FEATURES = 2000
RATIO_TEST = 0.75
RANSAC_THRESHOLD_PX = 3.0
MIN_MATCHES = 12
MIN_INLIERS = 15
MIN_INLIER_RATIO = 0.35
RNG_SEED = 20260101
PARAMETERS = {
    "orb_features": ORB_FEATURES,
    "ratio_test": RATIO_TEST,
    "ransac_threshold_px": RANSAC_THRESHOLD_PX,
    "min_matches": MIN_MATCHES,
    "min_inliers": MIN_INLIERS,
    "min_inlier_ratio": MIN_INLIER_RATIO,
    "rng_seed": RNG_SEED,
}


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _load_rgb(path: Path) -> np.ndarray:
    with Image.open(path) as image:
        image.seek(0)
        picture = ImageOps.exif_transpose(image).convert("RGB")
        return np.asarray(picture)


def _features(gray: np.ndarray, orb) -> tuple[np.ndarray, np.ndarray | None]:
    keypoints, descriptors = orb.detectAndCompute(gray, None)
    if descriptors is None or not keypoints:
        return np.zeros((0, 2), dtype=np.float32), None
    return np.float32([keypoint.pt for keypoint in keypoints]), descriptors


def match_pair(reference_gray: np.ndarray, target_gray: np.ndarray, orb=None) -> dict:
    """Estimate the homography mapping target pixels onto the reference frame."""
    orb = orb or cv2.ORB_create(nfeatures=ORB_FEATURES)
    result = {"matches": 0, "inliers": 0, "inlier_ratio": 0.0, "confidence": 0.0,
              "matrix": None, "reprojection_error_px": None, "reason": None}
    reference_points, reference_desc = _features(reference_gray, orb)
    target_points, target_desc = _features(target_gray, orb)
    if reference_desc is None or target_desc is None:
        result["reason"] = "no keypoints detected"
        return result
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
    raw = matcher.knnMatch(target_desc, reference_desc, k=2)
    good = [pair[0] for pair in raw
            if len(pair) == 2 and pair[0].distance < RATIO_TEST * pair[1].distance]
    result["matches"] = len(good)
    if len(good) < MIN_MATCHES:
        result["reason"] = f"insufficient matches ({len(good)} < {MIN_MATCHES})"
        return result
    source = np.float32([target_points[match.queryIdx] for match in good]).reshape(-1, 1, 2)
    destination = np.float32([reference_points[match.trainIdx] for match in good]).reshape(-1, 1, 2)
    cv2.setRNGSeed(RNG_SEED)
    matrix, mask = cv2.findHomography(source, destination, cv2.RANSAC, RANSAC_THRESHOLD_PX)
    if matrix is None or mask is None:
        result["reason"] = "homography estimation failed"
        return result
    inlier_mask = mask.reshape(-1).astype(bool)
    inliers = int(inlier_mask.sum())
    result["inliers"] = inliers
    result["inlier_ratio"] = round(inliers / len(good), 3)
    if inliers < MIN_INLIERS:
        result["reason"] = f"too few inliers ({inliers} < {MIN_INLIERS})"
        return result
    if result["inlier_ratio"] < MIN_INLIER_RATIO:
        result["reason"] = (f"inlier ratio too low "
                            f"({result['inlier_ratio']} < {MIN_INLIER_RATIO})")
        return result
    projected = cv2.perspectiveTransform(source, matrix)
    errors = np.linalg.norm(projected.reshape(-1, 2) - destination.reshape(-1, 2), axis=1)
    result["reprojection_error_px"] = round(float(errors[inlier_mask].max()), 4)
    strength = min(1.0, inliers / (MIN_INLIERS * 4))
    result["confidence"] = round(strength * result["inlier_ratio"], 3)
    result["matrix"] = matrix
    return result


def _warp_to_reference(target_rgb: np.ndarray, matrix: np.ndarray,
                       size: tuple[int, int]) -> Image.Image:
    height, width = target_rgb.shape[:2]
    alpha = np.full((height, width), 255, dtype=np.uint8)
    rgba = np.dstack([target_rgb, alpha])
    warped = cv2.warpPerspective(rgba, matrix, size, flags=cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
    return Image.fromarray(warped, "RGBA")


def _reference_id(assets: list[dict], quality: dict | None, requested: str | None) -> str:
    if requested:
        if requested not in {asset["id"] for asset in assets}:
            raise ValueError(f"Unknown reference asset: {requested!r}")
        return requested
    representatives = [entry for entry in (quality or {}).get("assets", [])
                       if entry.get("representative")]
    if representatives:
        best = max(representatives, key=lambda entry: (
            entry["sharpness"], entry["width"] * entry["height"], entry["sha256"]))
        if best["id"] in {asset["id"] for asset in assets}:
            return best["id"]
    return min(assets, key=lambda asset: asset["sha256"])["id"]


def align_workspace(folder: Path, *, reference: str | None = None,
                    write_images: bool = True) -> dict:
    """Estimate alignment proposals from every asset onto the reference asset."""
    metadata = folder / "metadata"
    assets = _read(metadata / "assets.json") or []
    quality = _read(metadata / "quality.json")
    result = {
        "schema_version": ALIGNMENT_SCHEMA_VERSION,
        "machine": {"id": folder.name},
        "reference": None,
        "parameters": dict(PARAMETERS),
        "summary": {"assets": len(assets), "aligned": 0, "refused": 0, "skipped": 0},
        "pairs": [],
    }
    if not assets:
        return result
    reference_id = _reference_id(assets, quality, reference)
    by_id = {asset["id"]: asset for asset in assets}
    for asset in assets:
        source = folder / asset["original"]
        if not source.is_file() or sha256(source) != asset["sha256"]:
            raise ValueError(f"Original missing or altered: {source}")

    def working_image(asset: dict) -> Path:
        processed = asset.get("processed")
        candidate = folder / processed if processed else None
        if candidate is not None and candidate.is_file():
            return candidate
        return folder / asset["original"]

    reference_image = _load_rgb(working_image(by_id[reference_id]))
    reference_height, reference_width = reference_image.shape[:2]
    reference_gray = cv2.cvtColor(reference_image, cv2.COLOR_RGB2GRAY)
    result["reference"] = {"asset": reference_id, "width": reference_width,
                           "height": reference_height}
    aligned_dir = folder / "aligned"
    if write_images:
        aligned_dir.mkdir(parents=True, exist_ok=True)
        for stale in sorted(aligned_dir.glob("*.png")):
            stale.unlink()
    orb = cv2.ORB_create(nfeatures=ORB_FEATURES)
    pairs = []
    for asset in sorted(assets, key=lambda item: item["sha256"]):
        pair = {"id": asset["id"], "sha256": asset["sha256"]}
        if asset["id"] == reference_id:
            pairs.append({**pair, "status": "skipped", "reason": "reference asset"})
            continue
        target_rgb = _load_rgb(working_image(asset))
        target_gray = cv2.cvtColor(target_rgb, cv2.COLOR_RGB2GRAY)
        match = match_pair(reference_gray, target_gray, orb)
        entry = {**pair, "status": "refused", "matches": match["matches"],
                 "inliers": match["inliers"], "inlier_ratio": match["inlier_ratio"],
                 "confidence": match["confidence"], "matrix": None,
                 "reprojection_error_px": match["reprojection_error_px"],
                 "reason": match["reason"], "output": None}
        if match["matrix"] is not None:
            entry.update({
                "status": "aligned",
                "matrix": [[round(float(value), 9) for value in row]
                           for row in match["matrix"]],
                "output": f"aligned/{asset['id']}.png" if write_images else None,
            })
            if write_images:
                warped = _warp_to_reference(target_rgb, match["matrix"],
                                            (reference_width, reference_height))
                warped.save(folder / entry["output"], format="PNG")
        pairs.append(entry)
    result["pairs"] = pairs
    result["summary"] = {
        "assets": len(pairs),
        "aligned": sum(1 for pair in pairs if pair["status"] == "aligned"),
        "refused": sum(1 for pair in pairs if pair["status"] == "refused"),
        "skipped": sum(1 for pair in pairs if pair["status"] == "skipped"),
    }
    return result


def write_alignment(folder: Path, result: dict) -> Path:
    target = folder / "metadata" / "alignment.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(target)
    return target

