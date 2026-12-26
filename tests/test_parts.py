"""Phase 5 component regions: taxonomy validation, masked crops and quality heuristics."""

import hashlib
import json

import pytest
from PIL import Image, ImageDraw

from pinball_assets.cli import main
from pinball_assets.core import ingest, sha256
from pinball_assets.parts import TAXONOMY, export_parts, validate_region, write_parts

MACHINE = {"id": "stern-acdc-remastered", "editions": ["Premium", "Limited Edition"]}
PLATE = [(60, 50), (180, 50), (180, 140), (60, 140)]
DIAMOND = [(120, 50), (180, 95), (120, 140), (60, 95)]


def playfield_scene():
    image = Image.new("RGB", (300, 200), (30, 40, 30))
    draw = ImageDraw.Draw(image)
    draw.rectangle((60, 50, 180, 140), fill=(200, 30, 30))
    return image


@pytest.fixture
def workspace(tmp_path):
    source = tmp_path / "samples"
    source.mkdir()
    scene = source / "playfield.png"
    playfield_scene().save(scene)
    folder = tmp_path / "output" / "stern-acdc-remastered"
    assert ingest(folder, source) == 1
    return folder, hashlib.sha256(scene.read_bytes()).hexdigest()[:16]


def region(asset_id, polygon, **extra):
    return {"asset": asset_id, "category": "ramp", "polygon": polygon, **extra}


def test_taxonomy_covers_roadmap_categories():
    for key in ("ramp", "plastic", "insert", "flipper", "cannon", "bell", "train", "tnt",
                "wiring", "playfield", "backglass", "cabinet", "other"):
        assert key in TAXONOMY


def test_unknown_category_and_edition_are_rejected(workspace):
    folder, asset_id = workspace
    with pytest.raises(ValueError, match="Unknown component category"):
        export_parts(folder, {"regions": [region(asset_id, PLATE, category="topper")]}, MACHINE)
    with pytest.raises(ValueError, match="Unknown machine edition"):
        export_parts(folder, {"regions": [region(asset_id, PLATE, edition="Legacy")]}, MACHINE)


def test_region_references_unknown_asset(workspace):
    folder, _ = workspace
    with pytest.raises(ValueError, match="unknown asset"):
        export_parts(folder, {"regions": [region("ffffffffffffffff", PLATE)]}, MACHINE)


@pytest.mark.parametrize("bad", [
    {"polygon": [[0, 0], [10, 10]]},
    {"polygon": [["x", 0], [10, 10], [0, 20]]},
    {"polygon": [[0, 0], [50, 50], [100, 100]]},
    {"polygon": [[-5, 0], [50, 0], [50, 50], [-5, 50]]},
    {"polygon": PLATE, "review": "maybe"},
    {"polygon": PLATE, "source": "thumbnail"},
])
def test_invalid_regions_are_rejected(bad):
    with pytest.raises(ValueError):
        validate_region({"asset": "a", "category": "ramp", **bad}, (300, 200))


def test_aligned_region_exports_tight_crop_with_high_score(workspace):
    folder, asset_id = workspace
    result = export_parts(folder, {"regions": [region(asset_id, PLATE, label="left ramp")]},
                          MACHINE)
    record = result["regions"][0]
    assert record["status"] == "exported"
    assert record["label"] == "left ramp"
    assert record["bounding_box"] == [60, 50, 181, 141]
    assert record["quality"]["kind"] == "outline-edge-heuristic"
    assert record["quality"]["score"] > 0.6
    assert record["applicability"] == "unverified"
    with Image.open(folder / record["output"]) as crop:
        assert crop.size == (121, 91)
        assert crop.mode == "RGB"
        assert crop.getpixel((60, 45)) == (200, 30, 30)


def test_misplaced_region_scores_low(workspace):
    folder, asset_id = workspace
    inside_flat = [(80, 70), (100, 70), (100, 100), (80, 100)]
    result = export_parts(folder, {"regions": [region(asset_id, inside_flat)]}, MACHINE)
    record = result["regions"][0]
    assert record["status"] == "exported"
    assert record["quality"]["score"] < 0.2


def test_transparent_region_masks_outside_polygon(workspace):
    folder, asset_id = workspace
    result = export_parts(
        folder, {"regions": [region(asset_id, DIAMOND, transparent=True)]}, MACHINE)
    record = result["regions"][0]
    assert record["transparent"] is True
    assert result["summary"]["transparent"] == 1
    with Image.open(folder / record["output"]) as crop:
        assert crop.mode == "RGBA"
        assert crop.size == (121, 91)
        assert crop.getpixel((1, 1))[3] == 0
        assert crop.getpixel((60, 45))[3] == 255


def test_rejected_region_is_recorded_without_output(workspace):
    folder, asset_id = workspace
    result = export_parts(folder, {"regions": [region(asset_id, PLATE, review="rejected")]},
                          MACHINE)
    record = result["regions"][0]
    assert record["status"] == "rejected"
    assert record["output"] is None
    assert result["summary"]["rejected"] == 1
    assert not list((folder / "parts").rglob("*.png"))


def test_edition_applicability_is_explicit(workspace):
    folder, asset_id = workspace
    spec = {
        "taxonomy": [{"key": "ramp", "editions": ["Premium"]}],
        "regions": [
            region(asset_id, PLATE, edition="Premium"),
            region(asset_id, DIAMOND, edition="unverified"),
        ],
    }
    result = export_parts(folder, spec, MACHINE)
    applicability = [r["applicability"] for r in result["regions"]]
    assert applicability == ["declared", "unverified"]
    assert result["summary"]["unverified"] == 1
    ramp = next(entry for entry in result["taxonomy"] if entry["key"] == "ramp")
    assert ramp["editions"] == ["Premium"]


def test_rectified_source_requires_rectified_image(workspace):
    folder, asset_id = workspace
    spec = {"regions": [region(asset_id, PLATE, source="rectified")]}
    with pytest.raises(ValueError, match="rectified"):
        export_parts(folder, spec, MACHINE)
    rectified = folder / "rectified"
    rectified.mkdir(parents=True, exist_ok=True)
    playfield_scene().resize((150, 100)).save(rectified / f"{asset_id}.png")
    result = export_parts(folder, {"regions": [region(asset_id, [(20, 20), (80, 20), (80, 60),
                                                                 (20, 60)], source="rectified")]},
                          MACHINE)
    assert result["regions"][0]["status"] == "exported"
    assert result["regions"][0]["source"] == "rectified"


def test_originals_untouched_and_manifest_deterministic(workspace):
    folder, asset_id = workspace
    assets = json.loads((folder / "metadata" / "assets.json").read_text(encoding="utf-8"))
    original = folder / assets[0]["original"]
    before = sha256(original)
    spec = {"regions": [region(asset_id, PLATE)]}
    first = write_parts(folder, export_parts(folder, spec, MACHINE))
    second = write_parts(folder, export_parts(folder, spec, MACHINE))
    assert first.read_text(encoding="utf-8") == second.read_text(encoding="utf-8")
    assert sha256(original) == before
    data = json.loads(first.read_text(encoding="utf-8"))
    assert data["schema_version"] == 1
    assert data["machine"] == {"id": folder.name}


def test_cli_parts_command(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "samples"
    source.mkdir()
    playfield_scene().save(source / "playfield.png")
    folder = tmp_path / "output" / "demo"
    assert ingest(folder, source) == 1
    asset_id = json.loads(
        (folder / "metadata" / "assets.json").read_text(encoding="utf-8"))[0]["id"]
    config = tmp_path / "config.yaml"
    corners = ", ".join(f"[{x}, {y}]" for x, y in PLATE)
    config.write_text(
        "machine:\n  id: demo\n  editions:\n    - Premium\n"
        "components:\n  taxonomy:\n    - key: ramp\n      editions: [Premium]\n"
        "  regions:\n"
        f"    - asset: '{asset_id}'\n      category: ramp\n      edition: Premium\n"
        f"      polygon: [{corners}]\n",
        encoding="utf-8",
    )
    assert main(["parts", "--config", str(config)]) == 0
    metadata = json.loads(
        (folder / "metadata" / "parts.json").read_text(encoding="utf-8"))
    assert metadata["summary"]["exported"] == 1
    assert metadata["regions"][0]["applicability"] == "declared"
