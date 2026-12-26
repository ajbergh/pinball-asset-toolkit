"""Coverage compositing with per-pixel provenance, occlusion masks and photometric match.

Layers are placed by declared offsets, or generated from the alignment transforms
with ``auto_align``. Occlusion polygons (``exclude``) keep pixels out of a layer so
they stay uncovered until another real layer fills them; overlaps keep the earlier
layer and are counted; optional ``normalize: overlap-match`` fits a per-channel
gain/offset to the overlap with earlier layers. There is no generative fill:
uncovered pixels stay transparent and are recorded, and every pixel maps to a real
source layer through the provenance index.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw

from pinball_assets.parts import polygon_area, source_image

COMPOSITE_SCHEMA_VERSION = 2
LAYER_SOURCES = {"original", "rectified", "processed", "aligned"}
NORMALIZE_MODES = {"overlap-match"}
MIN_NORMALIZE_PIXELS = 64
GAIN_RANGE = (0.2, 5.0)


def _validate_canvas(spec) -> tuple[int, int]:
    canvas = spec.get("canvas")
    if (not isinstance(canvas, list) or len(canvas) != 2
            or not all(isinstance(value, int) and value > 0 for value in canvas)):
        raise ValueError("compositing.canvas must be [width, height] in positive integers")
    return canvas[0], canvas[1]


def _validate_offset(layer: dict) -> tuple[int, int]:
    offset = layer.get("offset", [0, 0])
    if (not isinstance(offset, list) or len(offset) != 2
            or not all(isinstance(value, int) for value in offset)):
        raise ValueError("layer offset must be [x, y] integers")
    return offset[0], offset[1]


def _validate_polygon(points, size) -> list[tuple[float, float]]:
    if not isinstance(points, list) or len(points) < 3:
        raise ValueError("layer mask polygon needs at least three points")
    corners = []
    for point in points:
        if len(point) != 2 or not all(isinstance(v, (int, float)) for v in point):
            raise ValueError("layer mask polygon uses numeric pixel coordinates")
        corners.append((float(point[0]), float(point[1])))
    width, height = size
    if any(not (0 <= x <= width and 0 <= y <= height) for x, y in corners):
        raise ValueError("layer mask polygon extends outside the image")
    if polygon_area(corners) <= 0:
        raise ValueError("layer mask polygon has no area")
    return corners


def _normalise_polygons(value, size, label: str = "exclude") -> list[list[tuple[float, float]]]:
    """Accept one polygon or a list of polygons and validate each against the image size."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise TypeError(f"layer {label} must be a polygon or a list of polygons")
    if not value:
        return []
    if all(isinstance(point, list) and len(point) == 2
           and all(isinstance(v, (int, float)) for v in point) for point in value):
        return [_validate_polygon(value, size)]
    polygons = []
    for polygon in value:
        if not isinstance(polygon, list):
            raise TypeError(f"layer {label} must be a polygon or a list of polygons")
        polygons.append(_validate_polygon(polygon, size))
    return polygons


def _layer_masks(size, layer: dict) -> tuple[Image.Image, Image.Image, int]:
    """Inclusion mask (operator polygon, default all), occlusion mask and occlusion count."""
    if layer.get("mask") is None:
        inclusion = Image.new("L", size, 255)
    else:
        inclusion = Image.new("L", size, 0)
        ImageDraw.Draw(inclusion).polygon(_validate_polygon(layer["mask"], size), fill=255)
    polygons = _normalise_polygons(layer.get("exclude"), size)
    exclusion = Image.new("L", size, 0)
    for polygon in polygons:
        ImageDraw.Draw(exclusion).polygon(polygon, fill=255)
    return inclusion, exclusion, len(polygons)


def _nonzero(mask: Image.Image) -> int:
    return mask.width * mask.height - mask.histogram()[0]


def _load_layer(folder: Path, asset: dict, kind: str) -> tuple[Image.Image, Image.Image | None]:
    if kind in {"original", "rectified"}:
        return source_image(folder, asset, kind).convert("RGB"), None
    if kind == "processed":
        processed = asset.get("processed")
        path = folder / processed if processed else None
        if path is None or not path.is_file():
            raise ValueError("source 'processed' requires a processed image for this asset")
        with Image.open(path) as image:
            return image.convert("RGB"), None
    path = folder / "aligned" / f"{asset['id']}.png"
    if not path.is_file():
        raise ValueError(
            "source 'aligned' requires an aligned image for this asset (run align first)")
    with Image.open(path) as image:
        rgba = image.convert("RGBA")
    return rgba.convert("RGB"), rgba.getchannel("A")


def _prepare(folder: Path, assets: dict, layer: dict):
    asset_id = layer.get("asset")
    if asset_id not in assets:
        raise ValueError(f"Layer references an unknown asset: {asset_id}")
    kind = layer.get("source", "original")
    if kind not in LAYER_SOURCES:
        raise ValueError("layer source must be original, rectified, processed or aligned")
    normalize = layer.get("normalize")
    if normalize is not None and normalize not in NORMALIZE_MODES:
        raise ValueError("layer normalize must be 'overlap-match'")
    image, alpha = _load_layer(folder, assets[asset_id], kind)
    crop = layer.get("crop")
    if crop is not None:
        if (not isinstance(crop, list) or len(crop) != 4
                or not all(isinstance(value, int) for value in crop)):
            raise ValueError("layer crop must be four integers [left, top, right, bottom]")
        left, top, right, bottom = crop
        if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
            raise ValueError("layer crop outside source image bounds")
        image = image.crop((left, top, right, bottom))
        if alpha is not None:
            alpha = alpha.crop((left, top, right, bottom))
    inclusion, exclusion, excluded_polygons = _layer_masks(image.size, layer)
    if alpha is not None:
        inclusion = ImageChops.multiply(inclusion, alpha)
    return (image.convert("RGB"), inclusion, exclusion, {"asset": asset_id, "source": kind},
            excluded_polygons, normalize)


def _overlap_match(image: Image.Image, canvas: Image.Image, box, window,
                   overlap_mask: Image.Image) -> tuple[Image.Image, dict]:
    """Match a layer's per-channel mean and standard deviation to the covered overlap."""
    layer_pixels = np.asarray(image.crop(box), dtype=np.float64)
    canvas_pixels = np.asarray(canvas.crop(window), dtype=np.float64)
    selected = np.asarray(overlap_mask) > 0
    pixels = int(selected.sum())
    if pixels < MIN_NORMALIZE_PIXELS:
        raise ValueError("normalize requires at least "
                         f"{MIN_NORMALIZE_PIXELS} overlapping pixels (found {pixels})")
    gains, offsets = [], []
    for channel in range(3):
        source = layer_pixels[:, :, channel][selected]
        target = canvas_pixels[:, :, channel][selected]
        source_std = float(source.std())
        target_std = float(target.std())
        gain = target_std / source_std if source_std > 1e-6 else 1.0
        gain = min(max(gain, GAIN_RANGE[0]), GAIN_RANGE[1])
        offset = float(target.mean()) - gain * float(source.mean())
        gains.append(round(gain, 6))
        offsets.append(round(offset, 6))
    array = np.asarray(image, dtype=np.float64)
    adjusted = np.empty_like(array)
    for channel in range(3):
        adjusted[:, :, channel] = array[:, :, channel] * gains[channel] + offsets[channel]
    adjusted = np.clip(np.rint(adjusted), 0, 255).astype(np.uint8)
    record = {"mode": "overlap-match", "pixels": pixels, "gain": gains, "offset": offsets}
    return Image.fromarray(adjusted, "RGB"), record


def _auto_layers(folder: Path, spec: dict, assets: dict) -> tuple[list[dict], dict]:
    alignment_path = folder / "metadata" / "alignment.json"
    if not alignment_path.is_file():
        raise ValueError("auto_align requires metadata/alignment.json (run align first)")
    alignment = json.loads(alignment_path.read_text(encoding="utf-8"))
    reference = alignment.get("reference")
    if not reference:
        raise ValueError("alignment has no reference asset")
    reference_id = reference["asset"]
    if reference_id not in assets:
        raise ValueError(f"alignment references an unknown asset: {reference_id}")
    occlusions = spec.get("occlusions") or {}
    if not isinstance(occlusions, dict):
        raise TypeError("compositing.occlusions must map asset ids to polygons")
    unknown = sorted(set(occlusions) - set(assets))
    if unknown:
        raise ValueError(f"occlusions reference unknown assets: {unknown}")
    normalize = spec.get("normalize", False)
    if not isinstance(normalize, bool):
        raise TypeError("compositing.normalize must be a boolean")
    processed = assets[reference_id].get("processed")
    has_processed = bool(processed) and (folder / processed).is_file()
    layers = [{
        "asset": reference_id,
        "source": "processed" if has_processed else "original",
        "offset": [0, 0],
        "exclude": occlusions.get(reference_id, []),
    }]
    ignored = []
    for pair in alignment.get("pairs", []):
        asset_id = pair.get("id")
        if pair.get("status") != "aligned" or not pair.get("output"):
            ignored.append(asset_id)
            continue
        if not (folder / pair["output"]).is_file():
            raise ValueError(f"alignment output missing: {pair['output']}")
        layer = {"asset": asset_id, "source": "aligned", "offset": [0, 0],
                 "exclude": occlusions.get(asset_id, [])}
        if normalize:
            layer["normalize"] = "overlap-match"
        layers.append(layer)
    info = {"reference": reference_id, "width": reference["width"],
            "height": reference["height"], "aligned_layers": len(layers) - 1,
            "ignored_pairs": ignored}
    return layers, info


def compose(folder: Path, spec: dict) -> dict:
    """Place declared or auto-aligned layers onto the canvas with provenance and coverage."""
    if not isinstance(spec, dict):
        raise TypeError("compositing section must be an object")
    manifest = folder / "metadata" / "assets.json"
    assets = {asset["id"]: asset for asset in
              json.loads(manifest.read_text(encoding="utf-8"))} if manifest.exists() else {}
    layers = spec.get("layers", [])
    if not isinstance(layers, list):
        raise TypeError("compositing.layers must be a list")
    auto_info = None
    if spec.get("auto_align", False):
        if layers:
            raise ValueError("compositing.layers cannot be combined with auto_align")
        layers, auto_info = _auto_layers(folder, spec, assets)
        if spec.get("canvas") is None:
            spec = {**spec, "canvas": [auto_info["width"], auto_info["height"]]}
    canvas_size = _validate_canvas(spec)
    canvas = Image.new("RGB", canvas_size, (0, 0, 0))
    covered = Image.new("L", canvas_size, 0)
    provenance = Image.new("L", canvas_size, 0)
    records = []
    excluded_masks = []
    for index, layer in enumerate(layers, start=1):
        if not isinstance(layer, dict):
            raise TypeError("Each compositing layer must be an object")
        (image, inclusion, exclusion, identity,
         excluded_polygons, normalize) = _prepare(folder, assets, layer)
        x, y = _validate_offset(layer)
        record = {"index": index, **identity, "offset": [x, y],
                  "crop": layer.get("crop"), "masked": layer.get("mask") is not None,
                  "excluded": excluded_polygons, "excluded_pixels": 0,
                  "excluded_filled_pixels": 0, "normalization": None}
        excluded_canvas = Image.new("L", canvas_size, 0)
        excluded_masks.append(excluded_canvas)
        left, top = max(0, x), max(0, y)
        right = min(canvas_size[0], x + image.width)
        bottom = min(canvas_size[1], y + image.height)
        if right <= left or bottom <= top:
            records.append({**record, "placed_pixels": 0, "overlapped_pixels": 0,
                            "clipped": True})
            continue
        box = (left - x, top - y, right - x, bottom - y)
        window = (left, top, right, bottom)
        inclusion_crop = inclusion.crop(box)
        exclusion_crop = exclusion.crop(box)
        region_mask = ImageChops.multiply(inclusion_crop, ImageChops.invert(exclusion_crop))
        available = ImageChops.invert(covered.crop(window))
        overlap = ImageChops.multiply(region_mask, covered.crop(window))
        excluded = ImageChops.multiply(ImageChops.multiply(inclusion_crop, exclusion_crop),
                                       available)
        excluded_canvas.paste(255, (left, top), excluded)
        normalization = None
        if normalize is not None:
            image, normalization = _overlap_match(image, canvas, box, window, overlap)
        effective = ImageChops.multiply(region_mask, available)
        canvas.paste(image.crop(box), (left, top), effective)
        covered.paste(255, (left, top), effective)
        provenance.paste(index, (left, top), effective)
        records.append({
            **record,
            "placed_pixels": _nonzero(effective),
            "overlapped_pixels": _nonzero(overlap),
            "clipped": box != (0, 0, image.width, image.height),
            "excluded_pixels": _nonzero(excluded),
            "normalization": normalization,
        })
    for record, excluded_canvas in zip(records, excluded_masks, strict=True):
        record["excluded_filled_pixels"] = _nonzero(
            ImageChops.multiply(excluded_canvas, covered))
    total = canvas_size[0] * canvas_size[1]
    covered_pixels = _nonzero(covered)
    missing = ImageChops.invert(covered)
    output_dir = folder / "composite"
    output_dir.mkdir(parents=True, exist_ok=True)
    composite = canvas.convert("RGBA")
    composite.putalpha(covered)
    composite.save(output_dir / "composite.png", format="PNG")
    provenance.save(output_dir / "provenance.png", format="PNG")
    missing.save(output_dir / "missing.png", format="PNG")
    summary = {
        "layers": len(records),
        "covered_pixels": covered_pixels,
        "missing_pixels": total - covered_pixels,
        "coverage_fraction": round(covered_pixels / total, 6),
        "overlap_pixels": sum(record["overlapped_pixels"] for record in records),
        "clipped_layers": sum(1 for record in records if record["clipped"]),
        "normalized_layers": sum(1 for record in records if record["normalization"]),
        "excluded_pixels": sum(record["excluded_pixels"] for record in records),
        "excluded_filled_pixels": sum(record["excluded_filled_pixels"] for record in records),
    }
    summary["excluded_unfilled_pixels"] = (summary["excluded_pixels"]
                                           - summary["excluded_filled_pixels"])
    missing_box = missing.getbbox()
    return {
        "schema_version": COMPOSITE_SCHEMA_VERSION,
        "machine": {"id": folder.name},
        "canvas": list(canvas_size),
        "auto_align": auto_info,
        "summary": summary,
        "missing_bbox": list(missing_box) if missing_box else None,
        "layers": records,
        "outputs": {
            "composite": "composite/composite.png",
            "provenance": "composite/provenance.png",
            "missing": "composite/missing.png",
        },
    }


def write_composite(folder: Path, result: dict) -> Path:
    target = folder / "metadata" / "composite.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(target)
    return target
