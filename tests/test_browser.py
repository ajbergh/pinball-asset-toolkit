"""Phase 9 offline browser: self-contained page, filters, coverage and link verification."""

import hashlib
import json
import zipfile

import pytest
from PIL import Image

from pinball_assets.browser import LinkParser, build_browser, verify_links
from pinball_assets.cli import main
from pinball_assets.composite import compose, write_composite
from pinball_assets.core import ingest, package, process
from pinball_assets.geometry import rectify, write_rectification
from pinball_assets.parts import export_parts, write_parts
from pinball_assets.quality import analyze, write_quality

CONFIG = {"machine": {"id": "stern-acdc-remastered", "name": "AC/DC Remastered",
                      "manufacturer": "Stern", "year": 2026,
                      "editions": ["Premium", "Limited Edition"]}}
QUAD = [(60, 50), (180, 50), (180, 140), (60, 140)]


def scene(colour):
    image = Image.new("RGB", (200, 180), (25, 25, 25))
    image.paste(colour, (60, 50, 180, 140))
    return image


@pytest.fixture
def workspace(tmp_path):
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
                 "target_size": [120, 90]}))
    write_parts(folder, export_parts(folder, {
        "regions": [{"asset": ids["a"], "category": "ramp",
                     "polygon": [[10, 10], [80, 10], [80, 70], [10, 70]],
                     "source": "rectified"}],
    }, CONFIG["machine"]))
    write_composite(folder, compose(folder, {"canvas": [200, 100], "layers": [
        {"asset": ids["a"], "offset": [0, 0]},
        {"asset": ids["b"], "offset": [100, 0]},
    ]}))
    return folder, ids


def test_offline_page_is_self_contained_and_linked(workspace):
    folder, _ = workspace
    result = build_browser(folder, CONFIG)
    page = folder / "browser" / "index.html"
    html = page.read_text(encoding="utf-8")
    parser = LinkParser()
    parser.feed(html)
    assert parser.external == []
    assert result["cards"] == 2
    assert result["links"]["broken"] == []
    assert result["links"]["checked"] > 4
    assert "http://" not in html and "https://" not in html
    for thumb in (folder / "browser" / "thumbs").glob("*.png"):
        with Image.open(thumb) as image:
            assert max(image.size) <= 240
    metadata = json.loads((folder / "metadata" / "browser.json").read_text(encoding="utf-8"))
    assert metadata == result


def test_filters_and_warnings_are_rendered(workspace):
    folder, ids = workspace
    build_browser(folder, CONFIG)
    html = (folder / "browser" / "index.html").read_text(encoding="utf-8")
    assert 'id="search"' in html and 'id="edition-filter"' in html
    assert 'id="host-filter"' in html and 'id="representative-only"' in html
    assert f'data-id="{ids["a"]}"' in html and f'data-id="{ids["b"]}"' in html
    assert 'data-host="local"' in html
    assert 'data-edition="unverified"' in html
    assert "licence unknown - redistribution not approved" in html
    assert "Coverage: 100.0%" in html
    assert "no composite built" not in html


def test_dashboard_without_composite_reports_it(tmp_path):
    source = tmp_path / "samples"
    source.mkdir()
    scene((120, 120, 120)).save(source / "a.png")
    folder = tmp_path / "output" / "stern-acdc-remastered"
    assert ingest(folder, source) == 1
    build_browser(folder, CONFIG)
    html = (folder / "browser" / "index.html").read_text(encoding="utf-8")
    assert "Coverage: no composite built" in html


def test_browser_works_from_extracted_package(workspace, tmp_path):
    folder, _ = workspace
    build_browser(folder, CONFIG)
    archive = package(folder)
    target = tmp_path / "extracted"
    with zipfile.ZipFile(archive) as zf:
        zf.extractall(target)
    extracted = target / folder.name
    page = extracted / "browser" / "index.html"
    assert page.is_file()
    links = verify_links(extracted, page)
    assert links["broken"] == []
    assert links["checked"] > 4
    html = page.read_text(encoding="utf-8")
    assert 'data-id="' in html


def test_broken_and_unsafe_links_are_detected(workspace, tmp_path):
    folder, _ = workspace
    build_browser(folder, CONFIG)
    page = folder / "browser" / "index.html"
    processed = next((folder / "processed").glob("*.png"))
    original_bytes = processed.read_bytes()
    processed.unlink()
    links = verify_links(folder, page)
    assert any(link.endswith(processed.name) for link in links["broken"])
    outside = tmp_path / "outside.png"
    outside.write_bytes(original_bytes)
    unsafe = folder / "browser" / "unsafe.html"
    unsafe.write_text(
        '<img src="../../outside.png"><img src="https://example.org/x.png">',
        encoding="utf-8",
    )
    check = verify_links(folder, unsafe)
    assert "../../outside.png" in check["broken"]
    assert "https://example.org/x.png" in check["broken"]
    assert check["external"] == ["https://example.org/x.png"]


def test_browser_page_is_deterministic(workspace):
    folder, _ = workspace
    build_browser(folder, CONFIG)
    page = folder / "browser" / "index.html"
    first = page.read_text(encoding="utf-8")
    build_browser(folder, CONFIG)
    assert page.read_text(encoding="utf-8") == first


def test_contact_sheets_are_written_and_linked(workspace):
    from pinball_assets import browser

    folder, _ = workspace
    result = build_browser(folder, CONFIG)
    assert result["contact_sheets"] == ["contact-sheets/sheet-01.jpg"]
    sheet = folder / "browser" / "contact-sheets" / "sheet-01.jpg"
    assert sheet.is_file()
    with Image.open(sheet) as image:
        assert image.size == (2 * browser.CONTACT_CELL[0], browser.CONTACT_CELL[1])
    html = (folder / "browser" / "index.html").read_text(encoding="utf-8")
    assert 'id="sheets"' in html
    assert 'href="contact-sheets/sheet-01.jpg"' in html
    metadata = json.loads((folder / "metadata" / "browser.json").read_text(encoding="utf-8"))
    assert metadata["contact_sheets"] == result["contact_sheets"]
    first_bytes = sheet.read_bytes()
    build_browser(folder, CONFIG)
    assert sheet.read_bytes() == first_bytes


def test_empty_workspace_has_no_contact_sheets(tmp_path):
    folder = tmp_path / "output" / "stern-acdc-remastered"
    result = build_browser(folder, CONFIG)
    assert result["cards"] == 0
    assert result["contact_sheets"] == []
    html = (folder / "browser" / "index.html").read_text(encoding="utf-8")
    assert 'id="sheets"' not in html


def test_cli_browser_command(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "samples"
    source.mkdir()
    scene((90, 90, 90)).save(source / "a.png")
    config = tmp_path / "config.yaml"
    config.write_text("machine:\n  id: demo\n  editions:\n    - Premium\n", encoding="utf-8")
    assert main(["ingest", "--config", str(config), "--input", str(source)]) == 0
    assert main(["process", "--config", str(config)]) == 0
    assert main(["browser", "--config", str(config)]) == 0
    page = tmp_path / "output" / "demo" / "browser" / "index.html"
    assert page.is_file()
    assert "Asset browser: demo" in page.read_text(encoding="utf-8")
