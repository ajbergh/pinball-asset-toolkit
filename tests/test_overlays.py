"""Phase 8 overlay previews: normalized placements drawn back on rectified assets."""

import hashlib
import json

from PIL import Image, ImageDraw

from pinball_assets.cli import main
from pinball_assets.core import ingest, process
from pinball_assets.geometry import rectify, write_rectification
from pinball_assets.overlays import OVERLAY_SCHEMA_VERSION, PALETTE, build_overlays
from pinball_assets.parts import export_parts, write_parts
from pinball_assets.quality import analyze, write_quality

CONFIG = {"machine": {"id": "stern-acdc-remastered", "name": "AC/DC Remastered",
                      "manufacturer": "Stern", "year": 2026,
                      "editions": ["Premium", "Limited Edition"]}}
QUAD = [(60, 50), (180, 50), (180, 140), (60, 140)]
TARGET = [120, 90]


def scene(colour):
    image = Image.new("RGB", (200, 180), (25, 25, 25))
    ImageDraw.Draw(image).rectangle((60, 50, 180, 140), fill=colour)
    return image


def build_workspace(tmp_path):
    source = tmp_path / "samples"
    source.mkdir()
    first, second = source / "a.png", source / "b.png"
    scene((190, 40, 40)).save(first)
    scene((40, 40, 190)).save(second)
    folder = tmp_path / "output" / "stern-acdc-remastered"
    assert ingest(folder, source) == 2
    process(folder)
    write_quality(folder, analyze(folder))
    ids = {name: hashlib.sha256(path.read_bytes()).hexdigest()[:16]
           for name, path in (("a", first), ("b", second))}
    write_rectification(folder, rectify(
        folder, {"asset": ids["a"], "corners": [list(p) for p in QUAD],
                 "target_size": TARGET}))
    write_parts(folder, export_parts(folder, {
        "taxonomy": [{"key": "ramp", "editions": ["Premium"]}],
        "regions": [
            {"asset": ids["a"], "category": "ramp", "edition": "Premium",
             "polygon": [[10, 10], [80, 10], [80, 70], [10, 70]], "source": "rectified"},
            {"asset": ids["a"], "category": "playfield",
             "polygon": [[60, 50], [180, 50], [180, 140], [60, 140]]},
            {"asset": ids["b"], "category": "playfield",
             "polygon": [[60, 50], [180, 50], [180, 140], [60, 140]]},
        ],
    }, CONFIG["machine"]))
    return folder, ids


def test_overlays_draw_normalized_placements_on_rectified_assets(tmp_path):
    folder, ids = build_workspace(tmp_path)
    result = build_overlays(folder, CONFIG)
    assert result["schema_version"] == OVERLAY_SCHEMA_VERSION
    assert result["machine"]["id"] == "stern-acdc-remastered"
    assert result["summary"] == {"overlays": 1, "placements": 2, "unmapped": 1}
    assert result["overlays"] == [{
        "asset": ids["a"], "output": f"overlays/{ids['a']}.png",
        "target_size": TARGET, "placements": 2,
    }]
    overlay = folder / "overlays" / f"{ids['a']}.png"
    with Image.open(overlay) as image:
        assert image.size == (120, 90)
        edge = {image.getpixel((45, 10)), image.getpixel((45, 11))}
        assert PALETTE["ramp"] in edge
    metadata = json.loads((folder / "metadata" / "overlays.json").read_text(encoding="utf-8"))
    assert metadata == result
    first_bytes = overlay.read_bytes()
    (folder / "overlays" / "stale.png").write_bytes(b"old")
    build_overlays(folder, CONFIG)
    assert overlay.read_bytes() == first_bytes
    assert not (folder / "overlays" / "stale.png").exists()


def test_overlays_empty_workspace(tmp_path):
    folder = tmp_path / "output" / "stern-acdc-remastered"
    result = build_overlays(folder, CONFIG)
    assert result["overlays"] == []
    assert result["summary"] == {"overlays": 0, "placements": 0, "unmapped": 0}
    assert (folder / "metadata" / "overlays.json").is_file()


def test_cli_overlays_command(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "samples"
    source.mkdir()
    scene((90, 90, 90)).save(source / "a.png")
    config = tmp_path / "config.yaml"
    config.write_text("machine:\n  id: demo\n  editions:\n    - Premium\n", encoding="utf-8")
    assert main(["ingest", "--config", str(config), "--input", str(source)]) == 0
    assert main(["process", "--config", str(config)]) == 0
    assert main(["overlays", "--config", str(config)]) == 0
    assert (tmp_path / "output" / "demo" / "metadata" / "overlays.json").is_file()
