"""Phase 6 coverage compositing: provenance, occlusion masks, photometric match, auto-align."""

import hashlib
import json
import random

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw

from pinball_assets.align import align_workspace, write_alignment
from pinball_assets.cli import main
from pinball_assets.composite import compose, write_composite
from pinball_assets.core import ingest, process

RED = (200, 10, 10)
BLUE = (10, 10, 200)
MATRIX = np.array([[0.86, -0.10, 48.0], [0.10, 0.86, 26.0], [0.0001, -0.00005, 1.0]])


def tile(colour):
    return Image.new("RGB", (100, 100), colour)


def striped_tile(values, width=100, height=100):
    image = Image.new("RGB", (width, height))
    pixels = image.load()
    for x in range(width):
        value = values[x % len(values)]
        for y in range(height):
            pixels[x, y] = (value, value, value)
    return image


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


def aligned_workspace(tmp_path):
    source = tmp_path / "samples"
    source.mkdir()
    reference = textured_scene()
    reference.save(source / "reference.png")
    view = cv2.warpPerspective(np.asarray(reference), MATRIX, (480, 640),
                               flags=cv2.INTER_LINEAR, borderValue=(24, 28, 34))
    Image.fromarray(view, "RGB").save(source / "view.png")
    folder = tmp_path / "output" / "stern-acdc-remastered"
    assert ingest(folder, source) == 2
    process(folder)
    ids = {name: hashlib.sha256((source / name).read_bytes()).hexdigest()[:16]
           for name in ("reference.png", "view.png")}
    result = align_workspace(folder, reference=ids["reference.png"])
    assert result["summary"]["aligned"] == 1
    write_alignment(folder, result)
    return folder, ids


@pytest.fixture
def workspace(tmp_path):
    source = tmp_path / "samples"
    source.mkdir()
    first, second = source / "a.png", source / "b.png"
    tile(RED).save(first)
    tile(BLUE).save(second)
    folder = tmp_path / "output" / "stern-acdc-remastered"
    assert ingest(folder, source) == 2
    ids = {name: hashlib.sha256(path.read_bytes()).hexdigest()[:16]
           for name, path in (("a", first), ("b", second))}
    return folder, ids


def test_full_coverage_records_provenance_per_pixel(workspace):
    folder, ids = workspace
    spec = {"canvas": [200, 100], "layers": [
        {"asset": ids["a"], "offset": [0, 0]},
        {"asset": ids["b"], "offset": [100, 0]},
    ]}
    result = compose(folder, spec)
    assert result["schema_version"] == 2
    assert result["auto_align"] is None
    assert result["summary"] == {
        "layers": 2, "covered_pixels": 20000, "missing_pixels": 0,
        "coverage_fraction": 1.0, "overlap_pixels": 0, "clipped_layers": 0,
        "normalized_layers": 0, "excluded_pixels": 0,
        "excluded_filled_pixels": 0, "excluded_unfilled_pixels": 0,
    }
    assert result["missing_bbox"] is None
    with Image.open(folder / "composite" / "provenance.png") as provenance:
        assert provenance.getpixel((10, 10)) == 1
        assert provenance.getpixel((150, 10)) == 2
    with Image.open(folder / "composite" / "composite.png") as composite:
        assert composite.mode == "RGBA"
        assert composite.getpixel((10, 10)) == (*RED, 255)
        assert composite.getpixel((150, 10)) == (*BLUE, 255)
    with Image.open(folder / "composite" / "missing.png") as missing:
        assert missing.getpixel((10, 10)) == 0


def test_uncovered_pixels_stay_transparent_and_are_mapped(workspace):
    folder, ids = workspace
    spec = {"canvas": [200, 100], "layers": [
        {"asset": ids["a"], "offset": [0, 0]},
        {"asset": ids["b"], "offset": [120, 0]},
    ]}
    result = compose(folder, spec)
    assert result["summary"]["missing_pixels"] == 2000
    assert result["summary"]["coverage_fraction"] == 0.9
    assert result["missing_bbox"] == [100, 0, 120, 100]  # gap between the two tiles
    with Image.open(folder / "composite" / "composite.png") as composite:
        assert composite.getpixel((110, 10))[3] == 0  # no generative fill
        assert composite.getpixel((10, 10))[3] == 255
        assert composite.getpixel((150, 10))[3] == 255
    with Image.open(folder / "composite" / "missing.png") as missing:
        assert missing.getpixel((110, 10)) == 255
        assert missing.getpixel((10, 10)) == 0


def test_overlap_keeps_first_layer_and_reports_conflict(workspace):
    folder, ids = workspace
    spec = {"canvas": [100, 100], "layers": [
        {"asset": ids["a"], "offset": [0, 0]},
        {"asset": ids["b"], "offset": [0, 0]},
    ]}
    result = compose(folder, spec)
    assert result["summary"]["overlap_pixels"] == 10000
    assert result["layers"][0]["placed_pixels"] == 10000
    assert result["layers"][1]["placed_pixels"] == 0
    assert result["layers"][1]["overlapped_pixels"] == 10000
    with Image.open(folder / "composite" / "provenance.png") as provenance:
        assert provenance.getpixel((50, 50)) == 1
    with Image.open(folder / "composite" / "composite.png") as composite:
        assert composite.getpixel((50, 50)) == (*RED, 255)


def test_clipped_layer_is_flagged(workspace):
    folder, ids = workspace
    spec = {"canvas": [200, 100], "layers": [{"asset": ids["a"], "offset": [150, 0]}]}
    result = compose(folder, spec)
    assert result["layers"][0]["placed_pixels"] == 5000
    assert result["layers"][0]["clipped"] is True
    assert result["summary"]["clipped_layers"] == 1


def test_layer_crop_and_polygon_mask(workspace):
    folder, ids = workspace
    spec = {"canvas": [50, 50], "layers": [
        {"asset": ids["a"], "offset": [0, 0], "crop": [0, 0, 50, 50],
         "mask": [[0, 0], [50, 0], [0, 50]]},
    ]}
    result = compose(folder, spec)
    placed = result["layers"][0]["placed_pixels"]
    assert 1000 < placed < 1500  # half of the 2500-pixel canvas
    assert result["summary"]["missing_pixels"] == 2500 - placed
    assert result["layers"][0]["masked"] is True
    assert result["layers"][0]["crop"] == [0, 0, 50, 50]
    with Image.open(folder / "composite" / "composite.png") as composite:
        assert composite.getpixel((5, 5))[3] == 255
        assert composite.getpixel((45, 45))[3] == 0


@pytest.mark.parametrize("spec", [
    {"layers": []},
    {"canvas": [0, 100], "layers": []},
    {"canvas": [100, 100], "layers": [{"asset": "ffffffffffffffff"}]},
    {"canvas": [100, 100], "layers": [{"asset": "a", "offset": [0]}]},
])
def test_invalid_compositing_config_is_rejected(workspace, spec):
    folder, _ = workspace
    with pytest.raises(ValueError):
        compose(folder, spec)


def test_invalid_layer_source_crop_and_mask_are_rejected(workspace):
    folder, ids = workspace
    with pytest.raises(ValueError, match="source"):
        compose(folder, {"canvas": [100, 100], "layers": [
            {"asset": ids["a"], "source": "thumbnail"}]})
    with pytest.raises(ValueError, match="crop"):
        compose(folder, {"canvas": [100, 100], "layers": [
            {"asset": ids["a"], "crop": [0, 0, 500, 500]}]})
    with pytest.raises(ValueError, match="polygon"):
        compose(folder, {"canvas": [100, 100], "layers": [
            {"asset": ids["a"], "mask": [[0, 0], [200, 200], [0, 200]]}]})


def test_composite_manifest_is_deterministic(workspace):
    folder, ids = workspace
    spec = {"canvas": [200, 100], "layers": [
        {"asset": ids["a"], "offset": [0, 0]},
        {"asset": ids["b"], "offset": [100, 0]},
    ]}
    first = write_composite(folder, compose(folder, spec))
    second = write_composite(folder, compose(folder, spec))
    assert first.read_text(encoding="utf-8") == second.read_text(encoding="utf-8")
    data = json.loads(first.read_text(encoding="utf-8"))
    assert data["machine"] == {"id": folder.name}
    assert data["outputs"]["provenance"] == "composite/provenance.png"


def test_cli_composite_command(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "samples"
    source.mkdir()
    first = source / "a.png"
    tile(RED).save(first)
    folder = tmp_path / "output" / "demo"
    assert ingest(folder, source) == 1
    asset_id = json.loads(
        (folder / "metadata" / "assets.json").read_text(encoding="utf-8"))[0]["id"]
    config = tmp_path / "config.yaml"
    config.write_text(
        "machine:\n  id: demo\ncompositing:\n  canvas: [100, 100]\n  layers:\n"
        f"    - asset: '{asset_id}'\n      offset: [0, 0]\n",
        encoding="utf-8",
    )
    assert main(["composite", "--config", str(config)]) == 0
    metadata = json.loads((folder / "metadata" / "composite.json").read_text(encoding="utf-8"))
    assert metadata["summary"]["coverage_fraction"] == 1.0


def test_occlusion_polygon_is_not_placed_or_counted_as_covered(workspace):
    folder, ids = workspace
    spec = {"canvas": [100, 100], "layers": [
        {"asset": ids["a"], "offset": [0, 0],
         "exclude": [[10, 10], [40, 10], [40, 40], [10, 40]]},
    ]}
    result = compose(folder, spec)
    layer = result["layers"][0]
    assert layer["excluded"] == 1
    assert layer["excluded_pixels"] == 961  # inclusive 31x31 pixel polygon
    assert layer["placed_pixels"] == 10000 - 961
    assert layer["excluded_filled_pixels"] == 0
    assert result["summary"]["excluded_pixels"] == 961
    assert result["summary"]["excluded_unfilled_pixels"] == 961
    assert result["summary"]["missing_pixels"] == 961
    with Image.open(folder / "composite" / "composite.png") as composite:
        assert composite.getpixel((20, 20))[3] == 0
        assert composite.getpixel((5, 5))[3] == 255
    with Image.open(folder / "composite" / "missing.png") as missing:
        assert missing.getpixel((20, 20)) == 255
    with Image.open(folder / "composite" / "provenance.png") as provenance:
        assert provenance.getpixel((20, 20)) == 0
        assert provenance.getpixel((5, 5)) == 1


def test_multiple_exclusion_polygons_are_counted(workspace):
    folder, ids = workspace
    spec = {"canvas": [100, 100], "layers": [
        {"asset": ids["a"], "offset": [0, 0], "exclude": [
            [[0, 0], [20, 0], [20, 20], [0, 20]],
            [[80, 80], [100, 80], [100, 100], [80, 100]],
        ]},
    ]}
    result = compose(folder, spec)
    assert result["layers"][0]["excluded"] == 2
    assert result["layers"][0]["excluded_pixels"] == 841
    assert result["summary"]["excluded_unfilled_pixels"] == 841


def test_occluded_pixels_are_filled_by_a_later_real_layer(workspace):
    folder, ids = workspace
    polygon = [[10, 10], [40, 10], [40, 40], [10, 40]]
    spec = {"canvas": [100, 100], "layers": [
        {"asset": ids["a"], "offset": [0, 0], "exclude": polygon},
        {"asset": ids["b"], "offset": [0, 0]},
    ]}
    result = compose(folder, spec)
    excluded = result["layers"][0]["excluded_pixels"]
    assert excluded == 961
    assert result["layers"][0]["excluded_filled_pixels"] == excluded
    assert result["layers"][1]["placed_pixels"] == excluded
    assert result["layers"][1]["overlapped_pixels"] == 10000 - excluded
    assert result["summary"]["excluded_filled_pixels"] == excluded
    assert result["summary"]["excluded_unfilled_pixels"] == 0
    assert result["summary"]["coverage_fraction"] == 1.0
    with Image.open(folder / "composite" / "composite.png") as composite:
        assert composite.getpixel((20, 20)) == (*BLUE, 255)
        assert composite.getpixel((5, 5)) == (*RED, 255)
    with Image.open(folder / "composite" / "provenance.png") as provenance:
        assert provenance.getpixel((20, 20)) == 2
        assert provenance.getpixel((5, 5)) == 1


def test_photometric_overlap_match_fits_gain_and_offset(tmp_path):
    source = tmp_path / "samples"
    source.mkdir()
    first, second = source / "a.png", source / "b.png"
    striped_tile([100, 140]).save(first)
    striped_tile([50, 150]).save(second)
    folder = tmp_path / "output" / "demo"
    assert ingest(folder, source) == 2
    ids = {name: hashlib.sha256(path.read_bytes()).hexdigest()[:16]
           for name, path in (("a", first), ("b", second))}
    spec = {"canvas": [200, 100], "layers": [
        {"asset": ids["a"], "offset": [0, 0]},
        {"asset": ids["b"], "offset": [50, 0], "normalize": "overlap-match"},
    ]}
    result = compose(folder, spec)
    normalization = result["layers"][1]["normalization"]
    assert normalization["mode"] == "overlap-match"
    assert normalization["pixels"] == 5000
    assert normalization["gain"] == pytest.approx([0.4, 0.4, 0.4], abs=1e-6)
    assert normalization["offset"] == pytest.approx([80.0, 80.0, 80.0], abs=1e-6)
    assert result["summary"]["normalized_layers"] == 1
    with Image.open(folder / "composite" / "composite.png") as composite:
        assert composite.getpixel((100, 10)) == (100, 100, 100, 255)
        assert composite.getpixel((101, 10)) == (140, 140, 140, 255)
    first_write = write_composite(folder, compose(folder, spec))
    second_write = write_composite(folder, compose(folder, spec))
    assert first_write.read_text(encoding="utf-8") == second_write.read_text(encoding="utf-8")


def test_normalize_requires_overlap_and_a_known_mode(workspace):
    folder, ids = workspace
    with pytest.raises(ValueError, match="overlapping pixels"):
        compose(folder, {"canvas": [200, 100], "layers": [
            {"asset": ids["a"], "offset": [0, 0]},
            {"asset": ids["b"], "offset": [100, 0], "normalize": "overlap-match"},
        ]})
    with pytest.raises(ValueError, match="normalize"):
        compose(folder, {"canvas": [100, 100], "layers": [
            {"asset": ids["a"], "normalize": "histogram"}]})


def test_invalid_exclude_polygons_are_rejected(workspace):
    folder, ids = workspace
    with pytest.raises(ValueError, match="polygon"):
        compose(folder, {"canvas": [100, 100], "layers": [
            {"asset": ids["a"], "exclude": [[0, 0], [200, 200], [0, 200]]}]})
    with pytest.raises(TypeError, match="exclude"):
        compose(folder, {"canvas": [100, 100], "layers": [
            {"asset": ids["a"], "exclude": "glare"}]})
    with pytest.raises(ValueError, match="polygon"):
        compose(folder, {"canvas": [100, 100], "layers": [
            {"asset": ids["a"], "exclude": [[[0, 0], [10, 10]]]}]})


def test_missing_processed_or_aligned_sources_are_rejected(workspace):
    folder, ids = workspace
    with pytest.raises(ValueError, match="processed"):
        compose(folder, {"canvas": [100, 100], "layers": [
            {"asset": ids["a"], "source": "processed"}]})
    with pytest.raises(ValueError, match="aligned"):
        compose(folder, {"canvas": [100, 100], "layers": [
            {"asset": ids["a"], "source": "aligned"}]})


def test_auto_align_places_reference_then_aligned_layers(tmp_path):
    folder, ids = aligned_workspace(tmp_path)
    polygon = [[20, 20], [160, 20], [160, 160], [20, 160]]
    spec = {"auto_align": True, "occlusions": {ids["reference.png"]: polygon}}
    result = compose(folder, spec)
    assert result["canvas"] == [480, 640]
    assert result["auto_align"] == {
        "reference": ids["reference.png"], "width": 480, "height": 640,
        "aligned_layers": 1, "ignored_pairs": [ids["reference.png"]],
    }
    assert [layer["source"] for layer in result["layers"]] == ["processed", "aligned"]
    reference_layer, view_layer = result["layers"]
    assert reference_layer["excluded"] == 1
    excluded = reference_layer["excluded_pixels"]
    assert excluded == 141 * 141
    assert reference_layer["excluded_filled_pixels"] == excluded
    assert view_layer["placed_pixels"] == excluded
    assert result["summary"]["coverage_fraction"] == 1.0
    assert result["summary"]["excluded_unfilled_pixels"] == 0
    with Image.open(folder / "composite" / "provenance.png") as provenance:
        assert provenance.getpixel((100, 120)) == 2  # hole filled by the aligned photo
        assert provenance.getpixel((300, 400)) == 1
    with Image.open(folder / "composite" / "composite.png") as composite:
        filled = composite.getpixel((100, 120))
    assert filled[3] == 255
    with Image.open(folder / "processed" / f"{ids['reference.png']}.png") as reference:
        rgb = reference.convert("RGB")
        candidates = [rgb.getpixel((x, y)) for x in range(97, 104) for y in range(117, 124)]
    assert min(max(abs(a - b) for a, b in zip(filled[:3], c)) for c in candidates) <= 30


def test_auto_align_normalize_records_overlap_match(tmp_path):
    folder, ids = aligned_workspace(tmp_path)
    result = compose(folder, {"auto_align": True, "normalize": True})
    view_layer = result["layers"][1]
    assert view_layer["asset"] == ids["view.png"]
    assert view_layer["normalization"]["mode"] == "overlap-match"
    assert view_layer["normalization"]["pixels"] > 1000
    assert result["summary"]["normalized_layers"] == 1
    assert result["auto_align"]["aligned_layers"] == 1


def test_auto_align_validation(workspace):
    folder, ids = workspace
    with pytest.raises(ValueError, match="alignment.json"):
        compose(folder, {"auto_align": True})
    alignment = folder / "metadata" / "alignment.json"
    alignment.write_text(json.dumps({"reference": None, "pairs": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="reference"):
        compose(folder, {"auto_align": True})
    alignment.write_text(json.dumps(
        {"reference": {"asset": ids["a"], "width": 100, "height": 100}, "pairs": []}),
        encoding="utf-8")
    with pytest.raises(ValueError, match="cannot be combined"):
        compose(folder, {"auto_align": True, "layers": [{"asset": ids["a"]}]})
    with pytest.raises(ValueError, match="unknown assets"):
        compose(folder, {"auto_align": True, "occlusions": {
            "ffffffffffffffff": [[[0, 0], [10, 0], [10, 10]]]}})
    with pytest.raises(TypeError, match="occlusions"):
        compose(folder, {"auto_align": True, "occlusions": ["bad"]})
    with pytest.raises(TypeError, match="normalize"):
        compose(folder, {"auto_align": True, "normalize": "yes"})


def test_aligned_and_processed_sources_place_layers(tmp_path):
    folder, ids = aligned_workspace(tmp_path)
    result = compose(folder, {"canvas": [480, 640], "layers": [
        {"asset": ids["view.png"], "source": "aligned", "offset": [0, 0]},
    ]})
    layer = result["layers"][0]
    assert layer["source"] == "aligned"
    assert 0 < layer["placed_pixels"] < 480 * 640  # alpha leaves warped border uncovered
    with Image.open(folder / "composite" / "composite.png") as composite:
        alpha = np.asarray(composite)[:, :, 3]
        assert int(alpha.min()) == 0 and int(alpha.max()) == 255
    processed = compose(folder, {"canvas": [480, 640], "layers": [
        {"asset": ids["reference.png"], "source": "processed", "offset": [0, 0]},
    ]})
    assert processed["layers"][0]["source"] == "processed"
    assert processed["summary"]["coverage_fraction"] == 1.0


def test_cli_composite_auto_align(tmp_path, monkeypatch):
    folder, ids = aligned_workspace(tmp_path)
    monkeypatch.chdir(tmp_path)
    config = tmp_path / "config.yaml"
    config.write_text("machine:\n  id: stern-acdc-remastered\n"
                      "compositing:\n  auto_align: true\n", encoding="utf-8")
    assert main(["composite", "--config", str(config)]) == 0
    metadata = json.loads((folder / "metadata" / "composite.json").read_text(encoding="utf-8"))
    assert metadata["auto_align"]["reference"] == ids["reference.png"]
    assert metadata["summary"]["coverage_fraction"] == 1.0
    assert metadata["summary"]["layers"] == 2

