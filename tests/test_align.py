"""Phase 6 alignment proposals: ORB/RANSAC homography recovery and aligned outputs."""

import hashlib
import json
import random

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw

from pinball_assets.align import align_workspace, write_alignment
from pinball_assets.cli import main
from pinball_assets.core import ingest, process, sha256

MATRIX = np.array([[0.86, -0.10, 48.0], [0.10, 0.86, 26.0], [0.0001, -0.00005, 1.0]])
SAMPLES = np.float32([[100, 120], [360, 140], [340, 520], [120, 500]]).reshape(-1, 1, 2)


def textured_scene(width=480, height=640, seed=42):
    rng = random.Random(seed)
    image = Image.new("RGB", (width, height), (24, 28, 34))
    draw = ImageDraw.Draw(image)
    for _ in range(260):
        x = rng.randint(10, width - 60)
        y = rng.randint(10, height - 60)
        w = rng.randint(10, 46)
        h = rng.randint(10, 46)
        colour = (rng.randint(60, 250), rng.randint(60, 250), rng.randint(60, 250))
        if rng.random() < 0.5:
            draw.rectangle((x, y, x + w, y + h), fill=colour)
        else:
            draw.ellipse((x, y, x + w, y + h), fill=colour)
    for x in range(0, width, 60):
        draw.line((x, 0, x, height), fill=(200, 200, 200), width=2)
    return image


def make_workspace(tmp_path, include_unrelated=False):
    source = tmp_path / "samples"
    source.mkdir()
    reference = textured_scene()
    reference.save(source / "reference.png")
    view = cv2.warpPerspective(np.asarray(reference), MATRIX, (480, 640),
                               flags=cv2.INTER_LINEAR, borderValue=(24, 28, 34))
    Image.fromarray(view, "RGB").save(source / "view.png")
    if include_unrelated:
        textured_scene(seed=7).save(source / "unrelated.png")
    folder = tmp_path / "output" / "stern-acdc-remastered"
    assert ingest(folder, source) == (3 if include_unrelated else 2)
    process(folder)
    ids = {name: hashlib.sha256((source / name).read_bytes()).hexdigest()[:16]
           for name in ("reference.png", "view.png", "unrelated.png")
           if (source / name).is_file()}
    return folder, ids


def test_align_recovers_known_homography_and_writes_aligned_png(tmp_path):
    folder, ids = make_workspace(tmp_path)
    result = align_workspace(folder, reference=ids["reference.png"])
    assert result["schema_version"] == 1
    assert result["machine"] == {"id": "stern-acdc-remastered"}
    assert result["reference"] == {"asset": ids["reference.png"], "width": 480, "height": 640}
    assert result["parameters"]["orb_features"] == 2000
    assert result["summary"] == {"assets": 2, "aligned": 1, "refused": 0, "skipped": 1}
    pairs = {pair["id"]: pair for pair in result["pairs"]}
    skipped = pairs[ids["reference.png"]]
    assert skipped["status"] == "skipped" and skipped["reason"] == "reference asset"
    aligned = pairs[ids["view.png"]]
    assert aligned["status"] == "aligned"
    assert aligned["matches"] >= 100 and aligned["inliers"] >= 100
    assert aligned["inlier_ratio"] >= 0.8
    assert aligned["confidence"] >= 0.8
    assert aligned["reprojection_error_px"] <= 4.0
    assert aligned["output"] == f"aligned/{ids['view.png']}.png"
    recovered = np.asarray(aligned["matrix"], dtype=np.float64)
    assert recovered.shape == (3, 3)
    view_points = cv2.perspectiveTransform(SAMPLES, MATRIX)
    mapped = cv2.perspectiveTransform(view_points, recovered).reshape(-1, 2)
    errors = np.linalg.norm(mapped - SAMPLES.reshape(-1, 2), axis=1)
    assert float(errors.max()) <= 3.0, f"homography error {errors}"
    with Image.open(folder / aligned["output"]) as image:
        assert image.size == (480, 640)
        assert image.mode == "RGBA"
        alpha = np.asarray(image)[:, :, 3]
        assert int(alpha.min()) == 0 and int(alpha.max()) == 255
        assert int(alpha[120, 100]) == 255
        pixel = image.convert("RGB").getpixel((100, 120))
    with Image.open(folder / "processed" / f"{ids['reference.png']}.png") as reference:
        expected = reference.convert("RGB").getpixel((100, 120))
    assert max(abs(a - b) for a, b in zip(pixel, expected)) <= 30
    for asset in json.loads((folder / "metadata" / "assets.json").read_text(encoding="utf-8")):
        assert sha256(folder / asset["original"]) == asset["sha256"]
def test_align_refuses_unrelated_image(tmp_path):
    folder, ids = make_workspace(tmp_path, include_unrelated=True)
    result = align_workspace(folder, reference=ids["reference.png"])
    assert result["summary"] == {"assets": 3, "aligned": 1, "refused": 1, "skipped": 1}
    pairs = {pair["id"]: pair for pair in result["pairs"]}
    unrelated = pairs[ids["unrelated.png"]]
    assert unrelated["status"] == "refused"
    assert unrelated["matrix"] is None and unrelated["output"] is None
    assert unrelated["confidence"] == 0.0
    assert "too few inliers" in unrelated["reason"] or "insufficient matches" in unrelated["reason"]
    assert not (folder / "aligned" / f"{ids['unrelated.png']}.png").exists()
    assert pairs[ids["view.png"]]["status"] == "aligned"


def test_align_is_deterministic_and_validates_reference(tmp_path):
    folder, ids = make_workspace(tmp_path)
    first = align_workspace(folder)
    second = align_workspace(folder)
    assert first == second
    assert first["reference"]["asset"] in {ids["reference.png"], ids["view.png"]}
    path = write_alignment(folder, first)
    write_alignment(folder, second)
    text = path.read_text(encoding="utf-8")
    assert json.loads(text)["summary"]["aligned"] == 1
    write_alignment(folder, align_workspace(folder))
    assert path.read_text(encoding="utf-8") == text
    with pytest.raises(ValueError, match="Unknown reference asset"):
        align_workspace(folder, reference="nope")


def test_align_empty_workspace(tmp_path):
    folder = tmp_path / "output" / "empty"
    result = align_workspace(folder)
    assert result["reference"] is None
    assert result["pairs"] == []
    assert result["summary"] == {"assets": 0, "aligned": 0, "refused": 0, "skipped": 0}


def test_cli_align_command(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "samples"
    source.mkdir()
    reference = textured_scene()
    reference.save(source / "reference.png")
    view = cv2.warpPerspective(np.asarray(reference), MATRIX, (480, 640),
                               flags=cv2.INTER_LINEAR, borderValue=(24, 28, 34))
    Image.fromarray(view, "RGB").save(source / "view.png")
    config = tmp_path / "config.yaml"
    config.write_text("machine:\n  id: demo\n", encoding="utf-8")
    assert main(["ingest", "--config", str(config), "--input", str(source)]) == 0
    assert main(["process", "--config", str(config)]) == 0
    assert main(["align", "--config", str(config)]) == 0
    metadata = json.loads((tmp_path / "output" / "demo" / "metadata" / "alignment.json")
                          .read_text(encoding="utf-8"))
    assert metadata["summary"]["aligned"] == 1
    assert metadata["summary"]["skipped"] == 1
    aligned_files = list((tmp_path / "output" / "demo" / "aligned").glob("*.png"))
    assert len(aligned_files) == 1

