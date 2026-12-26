"""Phase 6 coverage compositing: provenance map, missing-region map and no fill."""

import hashlib
import json

import pytest
from PIL import Image

from pinball_assets.cli import main
from pinball_assets.composite import compose, write_composite
from pinball_assets.core import ingest

RED = (200, 10, 10)
BLUE = (10, 10, 200)


def tile(colour):
    return Image.new("RGB", (100, 100), colour)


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
    assert result["schema_version"] == 1
    assert result["summary"] == {
        "layers": 2, "covered_pixels": 20000, "missing_pixels": 0,
        "coverage_fraction": 1.0, "overlap_pixels": 0, "clipped_layers": 0,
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

