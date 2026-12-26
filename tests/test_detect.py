"""Phase 4 automatic boundary proposals: OpenCV detection, confidence gating, auto rectify."""

import hashlib
import json
import math

import numpy as np
import pytest
from PIL import Image, ImageDraw

from pinball_assets.cli import main
from pinball_assets.core import ingest
from pinball_assets.detect import (
    DEFAULT_CONFIDENCE_THRESHOLD,
    detect_playfield,
    detect_workspace,
    write_detection,
)
from pinball_assets.geometry import rectify

QUAD = [(120, 60), (520, 40), (560, 420), (80, 440)]
TARGET = [400, 500]


def playfield_scene(scale=1.0):
    width, height = round(640 * scale), round(480 * scale)
    quad = [(x * scale, y * scale) for x, y in QUAD]
    image = Image.new("RGB", (width, height), (20, 20, 20))
    draw = ImageDraw.Draw(image)
    draw.polygon(quad, fill=(60, 120, 70))
    radius = 12 * scale
    for x, y in ((220, 150), (420, 140), (440, 330), (200, 340)):
        draw.ellipse((x * scale - radius, y * scale - radius,
                      x * scale + radius, y * scale + radius), fill=(200, 190, 40))
    draw.line((width / 2, height * 0.18, width / 2, height * 0.82), fill=(240, 240, 240),
              width=max(2, round(4 * scale)))
    return image, quad


def gradient_scene():
    image = Image.new("RGB", (480, 360))
    pixels = image.load()
    for y in range(360):
        for x in range(480):
            pixels[x, y] = (x % 256, y % 256, (x + y) % 256)
    draw = ImageDraw.Draw(image)
    for index in range(6):
        cx, cy = 60 + index * 70, 90 + (index % 3) * 80
        draw.ellipse((cx - 30, cy - 30, cx + 30, cy + 30), outline=(255, 255, 255), width=3)
    return image


def corner_error(detected, expected):
    return max(math.dist(tuple(a), tuple(b))
               for a, b in zip(detected, expected, strict=True))


def test_detects_tilted_playfield_quad():
    image, quad = playfield_scene()
    result = detect_playfield(image)
    assert result["method"] == "contour-quad"
    assert result["confidence"] >= 0.9
    assert result["edge_support"] == 1.0
    assert result["candidates"] >= 1
    assert corner_error(result["corners"], quad) <= 3.0


def test_detects_scaled_playfield_and_maps_to_original_pixels():
    image, quad = playfield_scene(2.5)
    result = detect_playfield(image)
    assert result["method"] == "contour-quad"
    assert result["confidence"] >= 0.9
    assert corner_error(result["corners"], quad) <= 6.0


def test_uncertain_images_produce_no_confident_candidate():
    solid = detect_playfield(Image.new("RGB", (320, 240), (5, 5, 5)))
    assert solid["corners"] is None
    assert solid["confidence"] == 0.0
    assert solid["method"] == "none"
    gradient = detect_playfield(gradient_scene())
    assert gradient["corners"] is None or gradient["confidence"] < DEFAULT_CONFIDENCE_THRESHOLD
    rng = np.random.default_rng(7)
    noise = Image.fromarray(rng.integers(0, 256, size=(240, 320, 3), dtype=np.uint8), "RGB")
    result = detect_playfield(noise)
    assert result["corners"] is None or result["confidence"] < DEFAULT_CONFIDENCE_THRESHOLD
@pytest.fixture
def workspace(tmp_path):
    scene, _ = playfield_scene()
    source = tmp_path / "samples"
    source.mkdir()
    scene.save(source / "playfield.png")
    Image.new("RGB", (120, 90), (5, 5, 5)).save(source / "other.png")
    folder = tmp_path / "output" / "stern-acdc-remastered"
    assert ingest(folder, source) == 2
    ids = {name: hashlib.sha256((source / name).read_bytes()).hexdigest()[:16]
           for name in ("playfield.png", "other.png")}
    return folder, ids


def test_rectify_auto_rectifies_confident_and_refuses_uncertain(workspace):
    folder, ids = workspace
    result = rectify(folder, {"auto": True, "target_size": TARGET})
    assert result["mode"] == "auto"
    assert result["landmarks"] is None
    assert result["confidence_threshold"] == DEFAULT_CONFIDENCE_THRESHOLD
    assert result["summary"] == {"assets": 2, "rectified": 1, "skipped": 0, "refused": 1}
    records = {record["id"]: record for record in result["assets"]}
    rectified = records[ids["playfield.png"]]
    assert rectified["status"] == "rectified"
    assert rectified["landmarks_source"] == "auto"
    assert rectified["detection_method"] == "contour-quad"
    assert rectified["confidence"] >= DEFAULT_CONFIDENCE_THRESHOLD
    assert rectified["reprojection_error_px"] < 1e-6
    assert corner_error(rectified["landmarks"], QUAD) <= 3.0
    with Image.open(folder / rectified["output"]) as image:
        assert image.size == tuple(TARGET)
    refused = records[ids["other.png"]]
    assert refused["status"] == "refused"
    assert refused["landmarks_source"] == "auto"
    assert refused["confidence"] == 0.0
    assert "below threshold" in refused["reason"]
    assert not (folder / "rectified" / f"{ids['other.png']}.png").exists()


@pytest.mark.parametrize("spec", [
    {"auto": True, "corners": [[0, 0], [10, 0], [10, 10], [0, 10]], "target_size": TARGET},
    {"auto": True, "target_size": TARGET, "confidence_threshold": 1.5},
    {"auto": True, "target_size": TARGET, "confidence_threshold": "high"},
    {"auto": True, "target_size": TARGET, "confidence_threshold": True},
    {"auto": True},
])
def test_auto_rectify_spec_is_validated(workspace, spec):
    folder, _ = workspace
    with pytest.raises(ValueError):
        rectify(folder, spec)


def test_detect_workspace_records_and_metadata(workspace):
    folder, ids = workspace
    result = detect_workspace(folder)
    assert result["threshold"] == DEFAULT_CONFIDENCE_THRESHOLD
    assert result["summary"] == {"assets": 2, "detected": 1, "uncertain": 1, "skipped": 0}
    records = {record["id"]: record for record in result["assets"]}
    detected = records[ids["playfield.png"]]
    assert detected["status"] == "detected"
    assert detected["method"] == "contour-quad"
    assert detected["corners"] and detected["confidence"] >= 0.9
    uncertain = records[ids["other.png"]]
    assert uncertain["status"] == "uncertain"
    assert uncertain["corners"] is None
    first = write_detection(folder, result)
    second = write_detection(folder, detect_workspace(folder))
    assert first.read_text(encoding="utf-8") == second.read_text(encoding="utf-8")
    assert json.loads(first.read_text(encoding="utf-8"))["machine"] == {"id": folder.name}
    selected = detect_workspace(folder, asset=ids["other.png"])
    assert selected["summary"] == {"assets": 2, "detected": 0, "uncertain": 1, "skipped": 1}
    with pytest.raises(ValueError, match="threshold"):
        detect_workspace(folder, threshold=1.5)


def test_cli_detect_and_auto_rectify(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "samples"
    source.mkdir()
    playfield_scene()[0].save(source / "playfield.png")
    Image.new("RGB", (120, 90), (5, 5, 5)).save(source / "other.png")
    config = tmp_path / "config.yaml"
    config.write_text(
        "machine:\n  id: demo\nprocessing:\n  rectify:\n    auto: true\n"
        f"    target_size: {TARGET}\n", encoding="utf-8")
    assert main(["ingest", "--config", str(config), "--input", str(source)]) == 0
    assert main(["detect", "--config", str(config)]) == 0
    detection = json.loads((tmp_path / "output" / "demo" / "metadata" / "detection.json")
                           .read_text(encoding="utf-8"))
    assert detection["summary"] == {"assets": 2, "detected": 1, "uncertain": 1, "skipped": 0}
    assert main(["detect", "--config", str(config), "--threshold", "1.0"]) == 0
    assert main(["rectify", "--config", str(config)]) == 0
    rectification = json.loads((tmp_path / "output" / "demo" / "metadata" / "rectification.json")
                               .read_text(encoding="utf-8"))
    assert rectification["mode"] == "auto"
    assert rectification["summary"]["rectified"] == 1
    assert rectification["summary"]["refused"] == 1

