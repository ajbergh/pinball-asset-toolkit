"""Phase 8 manifests: schema validation, coordinate transforms and normalized placements."""

import copy
import hashlib
import json

import pytest
from PIL import Image, ImageDraw

from pinball_assets.cli import main
from pinball_assets.core import ingest, process
from pinball_assets.geometry import multiply, project, rectify, write_rectification
from pinball_assets.manifests import (
    asset_manifest,
    load_schema,
    playfield_map,
    validate_instance,
    write_manifests,
)
from pinball_assets.parts import export_parts, write_parts
from pinball_assets.quality import analyze, write_quality

CONFIG = {"machine": {"id": "stern-acdc-remastered", "name": "AC/DC Remastered",
                      "manufacturer": "Stern", "year": 2026,
                      "editions": ["Premium", "Limited Edition"]}}
QUAD = [(60, 50), (180, 50), (180, 140), (60, 140)]
TARGET = [120, 90]


def scene():
    image = Image.new("RGB", (200, 180), (25, 25, 25))
    ImageDraw.Draw(image).rectangle((60, 50, 180, 140), fill=(190, 40, 40))
    return image


@pytest.fixture
def workspace(tmp_path):
    source = tmp_path / "samples"
    source.mkdir()
    path = source / "playfield.png"
    scene().save(path)
    folder = tmp_path / "output" / "stern-acdc-remastered"
    assert ingest(folder, source) == 1
    asset_id = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    return folder, asset_id


@pytest.fixture
def full_workspace(workspace):
    folder, asset_id = workspace
    process(folder)
    write_quality(folder, analyze(folder))
    write_rectification(folder, rectify(
        folder, {"asset": asset_id, "corners": [list(p) for p in QUAD],
                 "target_size": TARGET}))
    rectified_polygon = [[10, 10], [80, 10], [80, 70], [10, 70]]
    write_parts(folder, export_parts(folder, {
        "taxonomy": [{"key": "ramp", "editions": ["Premium"]}],
        "regions": [
            {"asset": asset_id, "category": "ramp", "edition": "Premium",
             "polygon": rectified_polygon, "source": "rectified"},
            {"asset": asset_id, "category": "playfield",
             "polygon": [[60, 50], [180, 50], [180, 140], [60, 140]]},
        ],
    }, CONFIG["machine"]))
    return folder, asset_id


def test_shipped_schemas_are_valid_json_schema_documents():
    for kind in ("asset-manifest", "playfield-map"):
        schema = load_schema(kind)
        assert schema["$schema"].startswith("https://json-schema.org/")
        assert schema["type"] == "object"
        assert schema["required"]


def test_asset_manifest_aggregates_workspace_metadata(full_workspace):
    folder, asset_id = full_workspace
    manifest = asset_manifest(folder, CONFIG)
    validate_instance("asset-manifest", manifest)
    assert manifest["schema_version"] == 1
    assert manifest["kind"] == "asset-manifest"
    assert manifest["machine"]["id"] == "stern-acdc-remastered"
    assert manifest["summary"] == {"assets": 1}
    entry = manifest["assets"][0]
    assert entry["id"] == asset_id
    assert len(entry["sha256"]) == 64
    assert entry["processed"].startswith("processed/")
    assert entry["rectified"]["target_size"] == TARGET
    assert entry["rectified"]["reprojection_error_px"] < 1e-6
    assert entry["quality"]["cluster"] == "c001"
    assert entry["quality"]["representative"] is True
    assert len(entry["parts"]) == 2
    assert entry["provenance"]["local_source_count"] == 1
    assert entry["provenance"]["source_urls"] == []


def test_asset_manifest_omits_absolute_local_paths(full_workspace):
    folder, _ = full_workspace
    text = json.dumps(asset_manifest(folder, CONFIG))
    assert str(folder).replace("\\", "/") not in text.replace("\\\\", "/").replace("\\", "/")
    assert "source_paths" not in text


def test_empty_workspace_produces_valid_manifests(tmp_path):
    folder = tmp_path / "output" / "stern-acdc-remastered"
    manifest = asset_manifest(folder, CONFIG)
    validate_instance("asset-manifest", manifest)
    assert manifest["summary"] == {"assets": 0}
    playfield = playfield_map(folder, CONFIG)
    validate_instance("playfield-map", playfield)
    assert playfield["transforms"] == [] and playfield["placements"] == []


def test_playfield_map_records_transform_registry(full_workspace):
    folder, asset_id = full_workspace
    result = playfield_map(folder, CONFIG)
    validate_instance("playfield-map", result)
    assert result["dimensions_verified"] is False
    assert "operator-supplied" in result["dimensions_note"]
    assert result["transforms"][0]["asset"] == asset_id
    transform = result["transforms"][0]
    assert transform["target_size"] == TARGET
    assert transform["rectified_to_normalized"][0][0] == pytest.approx(1 / TARGET[0])
    assert project(transform["source_to_normalized"], QUAD[0]) == pytest.approx(
        (0.0, 0.0), abs=1e-6)


def test_placements_use_the_declared_source_space(full_workspace):
    folder, asset_id = full_workspace
    result = playfield_map(folder, CONFIG)
    rectified, original = result["placements"]
    assert rectified["source"] == "rectified"
    assert rectified["normalized_polygon"][0] == pytest.approx(
        [10 / TARGET[0], 10 / TARGET[1]], abs=1e-9)
    assert rectified["normalized_polygon"][2] == pytest.approx(
        [80 / TARGET[0], 70 / TARGET[1]], abs=1e-9)
    assert rectified["uncertainty"] == "operator-annotation"
    transform = next(t for t in result["transforms"] if t["asset"] == asset_id)
    scale = [[1 / TARGET[0], 0, 0], [0, 1 / TARGET[1], 0], [0, 0, 1]]
    combined = multiply(scale, transform["source_to_rectified"])
    assert original["normalized_polygon"][2] == pytest.approx(
        list(project(combined, [180, 140])), abs=1e-6)
    assert original["unmapped_reason"] is None
    assert result["summary"] == {"transforms": 1, "placements": 2, "unmapped_placements": 0}


def test_placement_without_rectification_is_marked_unmapped(workspace):
    folder, asset_id = workspace
    write_parts(folder, export_parts(folder, {
        "regions": [{"asset": asset_id, "category": "playfield",
                     "polygon": [[60, 50], [180, 50], [180, 140], [60, 140]]}],
    }, CONFIG["machine"]))
    result = playfield_map(folder, CONFIG)
    validate_instance("playfield-map", result)
    assert result["placements"][0]["normalized_polygon"] is None
    assert "no rectification transform" in result["placements"][0]["unmapped_reason"]
    assert result["summary"]["unmapped_placements"] == 1


def test_validator_rejects_broken_instances(full_workspace):
    folder, _ = full_workspace
    manifest = asset_manifest(folder, CONFIG)
    broken = copy.deepcopy(manifest)
    del broken["assets"][0]["sha256"]
    with pytest.raises(ValueError, match="missing required property sha256"):
        validate_instance("asset-manifest", broken)
    wrong = copy.deepcopy(manifest)
    wrong["schema_version"] = 2
    with pytest.raises(ValueError, match="constant"):
        validate_instance("asset-manifest", wrong)
    extra = copy.deepcopy(manifest)
    extra["unexpected"] = True
    with pytest.raises(ValueError, match="unexpected property"):
        validate_instance("asset-manifest", extra)
    bad_map = playfield_map(folder, CONFIG)
    bad_map["placements"][0]["source"] = "thumbnail"
    with pytest.raises(ValueError, match="not one of"):
        validate_instance("playfield-map", bad_map)


def test_manifest_files_are_written_and_deterministic(full_workspace):
    folder, _ = full_workspace
    first = write_manifests(folder, CONFIG)
    second = write_manifests(folder, CONFIG)
    assert first["asset-manifest"].name == "asset-manifest.v1.json"
    assert first["playfield-map"].name == "playfield-map.v1.json"
    for kind in first:
        assert first[kind].read_text(encoding="utf-8") == second[kind].read_text(
            encoding="utf-8")
    data = json.loads(first["playfield-map"].read_text(encoding="utf-8"))
    assert data["schema_version"] == 1


def test_cli_manifest_command(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "samples"
    source.mkdir()
    scene().save(source / "playfield.png")
    config = tmp_path / "config.yaml"
    config.write_text(
        "machine:\n  id: demo\n  name: Demo\n  manufacturer: Example\n  year: 2026\n",
        encoding="utf-8",
    )
    assert main(["ingest", "--config", str(config), "--input", str(source)]) == 0
    assert main(["manifest", "--config", str(config)]) == 0
    metadata = tmp_path / "output" / "demo" / "metadata"
    assert (metadata / "asset-manifest.v1.json").is_file()
    assert (metadata / "playfield-map.v1.json").is_file()
    data = json.loads((metadata / "asset-manifest.v1.json").read_text(encoding="utf-8"))
    assert data["summary"] == {"assets": 1}

