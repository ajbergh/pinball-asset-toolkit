"""End-to-end local workflow and guardrail tests."""

import hashlib
import json
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from pinball_assets.cli import main
from pinball_assets.core import ingest, load_config, process, report


def test_invalid_config(tmp_path):
    config = tmp_path / "machine.yaml"
    config.write_text("machine:\n  id: ../escape\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(config)


def test_ingest_process_report_package(tmp_path):
    source = tmp_path / "samples"
    source.mkdir()
    picture = source / "playfield.png"
    Image.new("RGB", (40, 60), "blue").save(picture)
    second = source / "duplicate.png"
    second.write_bytes(picture.read_bytes())
    folder = tmp_path / "output" / "machine"
    assert ingest(folder, source) == 1
    assert ingest(folder, source) == 0
    assert process(folder, [5, 10, 35, 55]) == 1
    assert report(folder) == {"assets": 1, "processed": 1}
    assets = json.loads((folder / "metadata" / "assets.json").read_text())
    assert len(assets[0]["source_paths"]) == 2
    original = folder / assets[0]["original"]
    assert hashlib.sha256(original.read_bytes()).hexdigest() == assets[0]["sha256"]
    with Image.open(folder / assets[0]["processed"]) as im:
        assert im.size == (30, 45)
    from pinball_assets.core import package

    archive = package(folder)
    with zipfile.ZipFile(archive) as zf:
        assert zf.testzip() is None
        assert f"machine/{assets[0]['processed']}" in zf.namelist()


def test_palette_transparency_is_preserved(tmp_path):
    source = tmp_path / "samples"
    source.mkdir()
    logo = Image.new("P", (24, 24))
    logo.putpalette([255, 0, 0, 0, 0, 255] + [0] * (768 - 6))
    logo.save(source / "logo.png", transparency=0)
    folder = tmp_path / "output" / "machine"
    assert ingest(folder, source) == 1
    assert process(folder) == 1
    assets = json.loads((folder / "metadata" / "assets.json").read_text(encoding="utf-8"))
    with Image.open(folder / assets[0]["processed"]) as processed:
        assert processed.mode == "RGBA"
        assert processed.size == (24, 24)


def test_cli_init(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = tmp_path / "config.yaml"
    config.write_text("machine:\n  id: demo\n", encoding="utf-8")
    assert main(["init", "--config", str(config)]) == 0
    assert (tmp_path / "output" / "demo" / "originals").is_dir()


def test_cli_info_reports_paths_and_resources(capsys):
    assert main(["info"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["frozen"] is False
    assert data["vpmu_snapshot"]["machines"] >= 45
    assert data["stern_spike3_machines"]["confirmed"] == 4
    assert data["stern_spike3_machines"]["unconfirmed"] == 2
    assert data["stern_spike3_machines"]["fetched_at"]
    assert "asset-manifest.v1.schema.json" in data["schemas"]
    assert "playfield-map.v1.schema.json" in data["schemas"]
    assert Path(data["working_root"]) == Path(data["bundle_root"])


def test_frozen_paths_point_at_bundle_and_executable(monkeypatch, tmp_path):
    from pinball_assets import paths

    monkeypatch.setattr(paths.sys, "frozen", True, raising=False)
    monkeypatch.setattr(paths.sys, "_MEIPASS", str(tmp_path / "bundle"), raising=False)
    monkeypatch.setattr(paths.sys, "executable", str(tmp_path / "app" / "pinball.exe"))
    assert paths.is_frozen() is True
    assert paths.bundle_root() == (tmp_path / "bundle").resolve()
    assert paths.working_root() == (tmp_path / "app").resolve()
    assert paths.resource_dir("data") == (tmp_path / "bundle").resolve() / "data"


def test_reject_input_workspace(tmp_path):
    folder = tmp_path / "output"
    folder.mkdir()
    with pytest.raises(ValueError):
        ingest(folder, folder)
