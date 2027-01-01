import hashlib
import json
import zipfile

import pytest
from PIL import Image, ImageDraw

from pinball_assets.cli import main
from pinball_assets.core import ingest, process
from pinball_assets.finalize import export_final, verify_final_archive


def view_a(width=800, height=400):
    image = Image.new("RGB", (width, height), (18, 24, 56))
    draw = ImageDraw.Draw(image)
    for x in range(0, width, 40):
        draw.line((x, 0, width - x, height), fill=(200 - x % 160, 120 + x % 100, 60), width=3)
    for i in range(6):
        draw.ellipse((30 + i * 70, 40 + (i % 3) * 50, 90 + i * 70, 100 + (i % 3) * 50),
                     outline=(250, 240, 30), width=4)
    draw.rectangle((width // 3, height // 3, 2 * width // 3, 2 * height // 3),
                   fill=(220, 40, 40))
    return image


def view_b(width=360, height=180):
    image = Image.new("RGB", (width, height), (40, 60, 20))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, width, height // 3), fill=(10, 200, 240))
    draw.line((0, 0, width, height), fill=(255, 255, 255), width=9)
    draw.polygon([(width // 2, height - 10), (width // 2 + 60, height - 10),
                  (width // 2 + 30, height // 2)], fill=(230, 120, 20))
    return image


def make_workspace(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    base = view_a()
    base.save(source / "full.png")
    white = Image.new("RGB", (520, 330), (255, 255, 255))
    white.paste(base.resize((400, 200), Image.Resampling.LANCZOS), (70, 80))
    white.save(source / "copy.jpg", quality=92)
    view_b().save(source / "other.png")
    folder = tmp_path / "output" / "demo"
    assert ingest(folder, source) == 3
    assert process(folder) == 3
    config = {
        "machine": {"id": "demo", "name": "Demo", "manufacturer": "Example",
                    "editions": ["Premium", "Limited Edition"]},
        "processing": {"crop": None},
    }
    return folder, config


def test_finalize_writes_only_deduped_png_zip(tmp_path):
    folder, config = make_workspace(tmp_path)
    result = export_final(folder, config)
    assert result["final_images"] == 2
    assert result["collapsed_duplicates"] == 1
    archive = folder.parent / "demo-final.zip"
    assert archive == tmp_path / "output" / "demo-final.zip"
    assert result["archive"] == str(archive)
    with zipfile.ZipFile(archive) as bundle:
        names = bundle.namelist()
        assert len(names) == 2
        assert all(name.endswith(".png") for name in names)
        assert all(name.startswith("unverified/") for name in names)
        assert not any(name.startswith(("downloads/", "originals/", "processed/"))
                       for name in names)
        assert "manifest.json" not in names
    final_dir = folder / "final"
    manifest = json.loads((final_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["summary"]["final_images"] == 2
    assert manifest["summary"]["originals"] == 3
    assert manifest["summary"]["clusters"] == 2
    assert manifest["summary"]["collapsed_duplicates"] == 1
    assert len(manifest["assets"]) == 2
    for entry in manifest["assets"]:
        path = final_dir / entry["file"]
        assert path.is_file()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["png_sha256"]
        with Image.open(path) as image:
            assert image.format == "PNG"
    assert (final_dir / "unverified-contact-sheet.jpg").is_file()
    assert (folder / "originals").is_dir()


def test_finalize_groups_editions_and_cleans_work_dirs(tmp_path):
    folder, config = make_workspace(tmp_path)
    assets_path = folder / "metadata" / "assets.json"
    assets = json.loads(assets_path.read_text(encoding="utf-8"))
    for asset, edition, url, page, evidence in [
        (assets[0], "Premium", "https://site-assets.plasmic.app/fa9449c35a20dea04a02a7f222aa9f98.webp",
         "https://www.sternpinball.com/game/fallout/premium/",
         "Stern CMS gameModels[Premium]/Backglass (Prem Backglass.webp, 2500x1563)"),
        (assets[1], "Limited Edition",
         "https://pinballtycoon.com/wp-content/uploads/2026/12/Fallout-Limited-Detail-2.webp",
         "https://pinballtycoon.com/products/fallout-limited/",
         "product page image alt: Fallout Limited - details photo 2"),
        (assets[2], "Premium", "https://site-assets.plasmic.app/612e78057e910d422f3f4e46b1802d00.webp",
         "https://www.sternpinball.com/game/fallout/premium/",
         "Stern CMS gameModels[Premium]/Playfield (Prem Playfield.webp, 1476x2500)"),
    ]:
        asset["edition"] = edition
        asset["source_urls"] = [{
            "url": url, "final_url": url,
            "sources": [{"page_url": page, "evidence": evidence, "edition": edition}],
        }]
    assets_path.write_text(json.dumps(assets, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (folder / "downloads").mkdir()
    (folder / "downloads" / "cached.bin").write_bytes(b"cache")
    (folder / "pages").mkdir()
    (folder / "pages" / "page.html").write_text("<html></html>", encoding="utf-8")
    (folder / "keep.txt").write_text("operator note", encoding="utf-8")

    result = export_final(folder, config, clean_work=True)
    archive = folder.parent / "demo-final.zip"
    with zipfile.ZipFile(archive) as bundle:
        names = bundle.namelist()
        assert names == sorted(names)
        assert all(name.endswith(".png") for name in names)
    for name in ("processed", "downloads", "pages"):
        assert not (folder / name).exists()
        assert name in result["cleaned"]
    assert (folder / "originals").is_dir()
    assert "originals" not in result["cleaned"]
    assert result["archive_verified"] is True
    assert (folder / "final").is_dir()
    assert (folder / "metadata" / "assets.json").is_file()
    assert (folder / "keep.txt").read_text(encoding="utf-8") == "operator note"
    manifest = json.loads((folder / "final" / "manifest.json").read_text(encoding="utf-8"))
    assert {entry["edition"] for entry in manifest["assets"]} == {"Premium", "Limited Edition"}
    files = {entry["file"] for entry in manifest["assets"]}
    assert any(file.startswith("premium/") for file in files)
    assert any(file.startswith("limited-edition/") for file in files)


def test_cli_finalize_with_clean_work(tmp_path, monkeypatch, capsys):
    folder, _config = make_workspace(tmp_path)
    config_path = tmp_path / "configs" / "machines" / "demo.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        "machine:\n"
        "  id: demo\n"
        "  name: Demo\n"
        "  manufacturer: Example\n"
        "workspace: output/demo\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    assert main(["finalize", "--config", str(config_path), "--clean-work"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["final_images"] == 2
    assert summary["archive_entries"] == 2
    assert (tmp_path / "output" / "demo-final.zip").is_file()
    assert set(summary["cleaned"]) >= {"processed"}
    assert "originals" not in summary["cleaned"]
    assert (folder / "originals").is_dir()
    assert not (folder / "processed").exists()
    assert (folder / "final" / "manifest.json").is_file()
    assert main(["finalize", "--config", str(config_path),
                 "--discard-originals"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["cleaned"] == ["originals"]
    assert not (folder / "originals").exists()
    assert (folder / "processed").is_dir()
    assert (folder / "final" / "manifest.json").is_file()


def test_discard_originals_is_separate_from_clean_work(tmp_path):
    folder, config = make_workspace(tmp_path)
    result = export_final(folder, config, discard_originals=True)
    assert result["cleaned"] == ["originals"]
    assert result["archive_verified"] is True
    assert not (folder / "originals").exists()
    assert (folder / "processed").is_dir()
    assert (folder / "final" / "manifest.json").is_file()
    assert (folder / "metadata" / "assets.json").is_file()


def test_verify_final_archive_rejects_tampered_zip(tmp_path):
    folder, config = make_workspace(tmp_path)
    export_final(folder, config)
    archive = folder.parent / "demo-final.zip"
    manifest = json.loads((folder / "final" / "manifest.json").read_text(encoding="utf-8"))
    with zipfile.ZipFile(archive) as bundle:
        items = {name: bundle.read(name) for name in bundle.namelist()}
    first = min(items)
    items[first] = items[first] + b"tampered"
    with zipfile.ZipFile(archive, "w") as bundle:
        for name, data in items.items():
            bundle.writestr(name, data)
    with pytest.raises(ValueError, match="SHA-256"):
        verify_final_archive(archive, folder / "final", manifest["assets"])


def test_cleanup_aborts_when_verification_fails(tmp_path, monkeypatch):
    from pinball_assets import finalize

    folder, config = make_workspace(tmp_path)
    calls = []

    def fail(*args, **kwargs):
        calls.append(True)
        raise ValueError("archive verification failed")

    monkeypatch.setattr(finalize, "verify_final_archive", fail)
    with pytest.raises(ValueError, match="archive verification failed"):
        export_final(folder, config, clean_work=True, discard_originals=True)
    assert calls
    assert (folder / "originals").is_dir()
    assert (folder / "processed").is_dir()
