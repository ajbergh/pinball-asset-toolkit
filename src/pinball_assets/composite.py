"""Manual-placement compositing with per-pixel provenance and missing-region maps.

Layers are positioned by operator-declared offsets on an operator-chosen canvas.
There is no automatic multi-photo alignment (feature matching), no blending and no
generative fill: where several layers overlap the earlier layer wins and the
overlap is counted, and pixels no layer covers stay transparent and are recorded.
"""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

from pinball_assets.parts import SOURCE_KINDS, polygon_area, source_image

COMPOSITE_SCHEMA_VERSION = 1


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


def _layer_mask(size, layer: dict) -> Image.Image:
    if layer.get("mask") is None:
        return Image.new("L", size, 255)
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).polygon(_validate_polygon(layer["mask"], size), fill=255)
    return mask


def _nonzero(mask: Image.Image) -> int:
    return mask.width * mask.height - mask.histogram()[0]


def _prepare(folder: Path, assets: dict, layer: dict):
    asset_id = layer.get("asset")
    if asset_id not in assets:
        raise ValueError(f"Layer references an unknown asset: {asset_id}")
    kind = layer.get("source", "original")
    if kind not in SOURCE_KINDS:
        raise ValueError("layer source must be original or rectified")
    image = source_image(folder, assets[asset_id], kind)
    crop = layer.get("crop")
    if crop is not None:
        if (not isinstance(crop, list) or len(crop) != 4
                or not all(isinstance(value, int) for value in crop)):
            raise ValueError("layer crop must be four integers [left, top, right, bottom]")
        left, top, right, bottom = crop
        if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
            raise ValueError("layer crop outside source image bounds")
        image = image.crop((left, top, right, bottom))
    mask = _layer_mask(image.size, layer)
    return image.convert("RGB"), mask, {"asset": asset_id, "source": kind}


def compose(folder: Path, spec: dict) -> dict:
    """Place declared layers onto the canvas, recording provenance and coverage."""
    if not isinstance(spec, dict):
        raise TypeError("compositing section must be an object")
    canvas_size = _validate_canvas(spec)
    layers = spec.get("layers", [])
    if not isinstance(layers, list):
        raise TypeError("compositing.layers must be a list")
    manifest = folder / "metadata" / "assets.json"
    assets = {asset["id"]: asset for asset in
              json.loads(manifest.read_text(encoding="utf-8"))} if manifest.exists() else {}
    canvas = Image.new("RGB", canvas_size, (0, 0, 0))
    covered = Image.new("L", canvas_size, 0)
    provenance = Image.new("L", canvas_size, 0)
    records = []
    for index, layer in enumerate(layers, start=1):
        if not isinstance(layer, dict):
            raise TypeError("Each compositing layer must be an object")
        image, mask, identity = _prepare(folder, assets, layer)
        x, y = _validate_offset(layer)
        record = {"index": index, **identity, "offset": [x, y],
                  "crop": layer.get("crop"), "masked": layer.get("mask") is not None}
        left, top = max(0, x), max(0, y)
        right = min(canvas_size[0], x + image.width)
        bottom = min(canvas_size[1], y + image.height)
        if right <= left or bottom <= top:
            records.append({**record, "placed_pixels": 0, "overlapped_pixels": 0,
                            "clipped": True})
            continue
        box = (left - x, top - y, right - x, bottom - y)
        region_mask = mask.crop(box)
        window = (left, top, right, bottom)
        overlap = ImageChops.multiply(region_mask, covered.crop(window))
        available = ImageChops.invert(covered.crop(window))
        effective = ImageChops.multiply(region_mask, available)
        canvas.paste(image.crop(box), (left, top), effective)
        covered.paste(255, (left, top), effective)
        provenance.paste(index, (left, top), effective)
        records.append({
            **record,
            "placed_pixels": _nonzero(effective),
            "overlapped_pixels": _nonzero(overlap),
            "clipped": box != (0, 0, image.width, image.height),
        })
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
    }
    missing_box = missing.getbbox()
    return {
        "schema_version": COMPOSITE_SCHEMA_VERSION,
        "machine": {"id": folder.name},
        "canvas": list(canvas_size),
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
