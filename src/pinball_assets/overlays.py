"""Overlay previews of normalized placements on rectified playfield assets.

Phase 8 leaves overlay previews open: this module draws the normalized part
placements from the playfield map back onto each rectified image so an operator
can see where the annotations land. It reads existing metadata only, invents no
geometry and never fills pixels in the source assets.
"""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from pinball_assets.manifests import playfield_map

OVERLAY_SCHEMA_VERSION = 1
DEFAULT_COLOUR = (255, 214, 10)
PALETTE = {
    "ramp": (255, 59, 48),
    "plastic": (255, 204, 0),
    "insert": (52, 199, 89),
    "flipper": (10, 132, 255),
    "cannon": (175, 82, 222),
    "bell": (255, 149, 0),
    "train": (90, 200, 250),
    "tnt": (255, 45, 85),
    "wiring": (142, 142, 147),
    "playfield": (255, 255, 255),
    "backglass": (48, 209, 88),
    "cabinet": (100, 210, 255),
    "other": (255, 214, 10),
}


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def build_overlays(folder: Path, config: dict) -> dict:
    """Write ``overlays/<asset>.png`` previews and ``metadata/overlays.json``."""
    metadata = folder / "metadata"
    rectification = _read(metadata / "rectification.json") or {}
    placements = playfield_map(folder, config).get("placements", [])
    overlays_dir = folder / "overlays"
    overlays_dir.mkdir(parents=True, exist_ok=True)
    for stale in sorted(overlays_dir.glob("*.png")):
        stale.unlink()
    font = ImageFont.load_default()
    overlays = []
    mapped_total = 0
    for record in rectification.get("assets", []):
        if record.get("status") != "rectified":
            continue
        source = folder / record["output"]
        if not source.is_file():
            raise ValueError(f"Rectified image missing: {source}")
        width, height = record["target_size"]
        own = [placement for placement in placements
               if placement.get("asset") == record["id"]
               and placement.get("normalized_polygon")]
        mapped_total += len(own)
        with Image.open(source) as image:
            image.seek(0)
            canvas = image.convert("RGB")
        draw = ImageDraw.Draw(canvas)
        for placement in own:
            colour = PALETTE.get(placement.get("category"), DEFAULT_COLOUR)
            points = [(round(x * width), round(y * height))
                      for x, y in placement["normalized_polygon"]]
            if len(points) < 3:
                continue
            draw.polygon(points, outline=colour, width=2)
            label = placement.get("label") or placement.get("category") or "part"
            draw.text((points[0][0] + 2, points[0][1] + 2), str(label), fill=colour, font=font)
        relative = f"overlays/{record['id']}.png"
        canvas.save(folder / relative, format="PNG")
        overlays.append({
            "asset": record["id"],
            "output": relative,
            "target_size": [width, height],
            "placements": len(own),
        })
    unmapped = sum(1 for placement in placements
                   if placement.get("normalized_polygon") is None)
    result = {
        "schema_version": OVERLAY_SCHEMA_VERSION,
        "machine": {"id": config.get("machine", {}).get("id", folder.name)},
        "overlays": overlays,
        "summary": {"overlays": len(overlays), "placements": mapped_total,
                    "unmapped": unmapped},
    }
    target = metadata / "overlays.json"
    metadata.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(target)
    return result
