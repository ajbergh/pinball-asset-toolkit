"""End-to-end local workflow and guardrail tests."""

import hashlib
import json
import zipfile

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


def test_cli_init(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = tmp_path / "config.yaml"
    config.write_text("machine:\n  id: demo\n", encoding="utf-8")
    assert main(["init", "--config", str(config)]) == 0
    assert (tmp_path / "output" / "demo" / "originals").is_dir()


def test_reject_input_workspace(tmp_path):
    folder = tmp_path / "output"
    folder.mkdir()
    with pytest.raises(ValueError):
        ingest(folder, folder)
