"""Phase 12 start: multi-machine portfolio and qualification records."""

import hashlib
import json

from PIL import Image, ImageDraw

from pinball_assets.browser import build_browser
from pinball_assets.cli import main
from pinball_assets.composite import compose, write_composite
from pinball_assets.core import ingest, process
from pinball_assets.geometry import rectify, write_rectification
from pinball_assets.manifests import write_manifests
from pinball_assets.overlays import build_overlays
from pinball_assets.parts import export_parts, write_parts
from pinball_assets.portfolio import build_portfolio, collect_portfolio
from pinball_assets.quality import analyze, write_quality

CONFIG = {"machine": {"id": "stern-acdc-remastered", "name": "AC/DC Remastered",
                      "manufacturer": "Stern", "year": 2026,
                      "editions": ["Premium", "Limited Edition"]}}
QUAD = [(60, 50), (180, 50), (180, 140), (60, 140)]


def scene(colour=(190, 40, 40)):
    image = Image.new("RGB", (200, 180), (25, 25, 25))
    ImageDraw.Draw(image).rectangle((60, 50, 180, 140), fill=colour)
    return image


def make_qualified_workspace(root):
    source = root.parent / "samples-acdc"
    source.mkdir(parents=True)
    path = source / "playfield.png"
    scene().save(path)
    folder = root / "stern-acdc-remastered"
    assert ingest(folder, source) == 1
    asset_id = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    assets_path = folder / "metadata" / "assets.json"
    assets = json.loads(assets_path.read_text(encoding="utf-8"))
    for asset in assets:
        asset["license"] = "operator-recorded"
    assets_path.write_text(json.dumps(assets, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    process(folder)
    write_quality(folder, analyze(folder))
    write_rectification(folder, rectify(
        folder, {"asset": asset_id, "corners": [list(p) for p in QUAD],
                 "target_size": [120, 90]}))
    write_parts(folder, export_parts(folder, {
        "taxonomy": [{"key": "ramp", "editions": ["Premium"]}],
        "regions": [{"asset": asset_id, "category": "ramp", "edition": "Premium",
                     "polygon": [[10, 10], [80, 10], [80, 70], [10, 70]],
                     "source": "rectified"}],
    }, CONFIG["machine"]))
    write_composite(folder, compose(folder, {"canvas": [200, 100], "layers": [
        {"asset": asset_id, "offset": [0, 0]}]}))
    write_manifests(folder, CONFIG)
    build_browser(folder, CONFIG)
    build_overlays(folder, CONFIG)
    return folder, asset_id


def make_partial_workspace(root):
    source = root.parent / "samples-godzilla"
    source.mkdir(parents=True)
    scene((40, 40, 190)).save(source / "a.png")
    folder = root / "godzilla"
    assert ingest(folder, source) == 1
    return folder
def make_portfolio_root(tmp_path):
    root = tmp_path / "output"
    make_qualified_workspace(root)
    make_partial_workspace(root)
    mystery = root / "mystery-workspace" / "metadata"
    mystery.mkdir(parents=True)
    (mystery / "assets.json").write_text("[]", encoding="utf-8")
    return root


def test_collect_portfolio_qualifies_workspaces(tmp_path):
    root = make_portfolio_root(tmp_path)
    portfolio = collect_portfolio(root)
    assert portfolio["schema_version"] == 1
    assert portfolio["root"] == "output"
    records = {record["machine"]["id"]: record for record in portfolio["machines"]}
    assert list(records) == ["godzilla", "mystery-workspace", "stern-acdc-remastered"]

    qualified = records["stern-acdc-remastered"]
    assert qualified["qualified"] is True and qualified["issues"] == []
    assert qualified["machine"]["known"] is True
    assert qualified["machine"]["title"] == "AC/DC Remastered"
    assert qualified["assets"] == 1 and qualified["processed"] == 1
    assert qualified["rectified"] == 1 and qualified["parts_exported"] == 1
    assert qualified["originals_intact"] is True
    assert qualified["licence_unknown_assets"] == 0
    assert qualified["composite"] == {"present": True, "coverage_fraction": 1.0}
    for kind in ("asset-manifest", "playfield-map"):
        assert qualified["manifests"][kind]["present"] is True
        assert qualified["manifests"][kind]["valid"] is True
        assert len(qualified["manifests"][kind]["sha256"]) == 64
    assert qualified["browser"]["cards"] == 1
    assert qualified["browser"]["contact_sheets"] == 1
    assert qualified["browser"]["broken_links"] == 0
    assert qualified["overlays"] == {"present": True, "overlays": 1}
    assert qualified["thumbnail"].startswith("browser/thumbs/")

    partial = records["godzilla"]
    assert partial["qualified"] is False
    assert partial["machine"]["platform"] == "SPIKE 2"
    assert partial["assets"] == 1 and partial["processed"] == 0
    assert partial["originals_intact"] is True
    issues = " | ".join(partial["issues"])
    assert "1 asset(s) not processed" in issues
    assert "no quality report (run analyze)" in issues
    assert "no rectification report" in issues
    assert "no parts report" in issues
    assert "no composite built" in issues
    assert "asset-manifest manifest missing" in issues
    assert "playfield-map manifest missing" in issues
    assert "browser not built" in issues
    assert "overlays not built" in issues
    assert "1 asset(s) with unknown licence (redistribution not approved)" in issues

    mystery = records["mystery-workspace"]
    assert mystery["machine"]["known"] is False
    assert mystery["machine"]["title"] == "mystery-workspace"
    assert mystery["issues"][0] == "no collected assets"
    assert mystery["qualified"] is False

    assert portfolio["summary"] == {
        "workspaces": 3,
        "qualified": 1,
        "assets": 2,
        "issues": sum(len(record["issues"]) for record in portfolio["machines"]),
        "licence_unknown_assets": 1,
    }


def test_build_portfolio_writes_verified_page_and_json(tmp_path):
    root = make_portfolio_root(tmp_path)
    result = build_portfolio(root)
    page = root / "portfolio" / "index.html"
    html = page.read_text(encoding="utf-8")
    assert "http://" not in html and "https://" not in html
    assert html.count("<style") == 1
    assert 'data-machine="stern-acdc-remastered"' in html
    assert 'data-machine="godzilla"' in html
    assert 'href="../stern-acdc-remastered/browser/index.html"' in html
    assert 'href="../stern-acdc-remastered/metadata/asset-manifest.v1.json"' in html
    assert 'src="../stern-acdc-remastered/browser/thumbs/' in html
    assert "qualified" in html and "issue(s)" in html
    assert "Unknown machine id" not in html
    assert "unknown machine id" in html
    assert result["page"] == "portfolio/index.html"
    assert result["links"]["broken"] == []
    assert result["links"]["checked"] > 2
    stored = json.loads((root / "portfolio" / "portfolio.json").read_text(encoding="utf-8"))
    assert stored == result
    first_html = html
    first_json = (root / "portfolio" / "portfolio.json").read_text(encoding="utf-8")
    build_portfolio(root)
    assert page.read_text(encoding="utf-8") == first_html
    assert (root / "portfolio" / "portfolio.json").read_text(encoding="utf-8") == first_json


def test_build_portfolio_empty_root(tmp_path):
    root = tmp_path / "empty-output"
    result = build_portfolio(root)
    assert result["summary"] == {"workspaces": 0, "qualified": 0, "assets": 0,
                                 "issues": 0, "licence_unknown_assets": 0}
    assert result["machines"] == []
    assert result["links"]["checked"] == 0
    html = (root / "portfolio" / "index.html").read_text(encoding="utf-8")
    assert "No machine workspaces with collected assets yet." in html


def test_cli_portfolio_command(tmp_path):
    root = make_portfolio_root(tmp_path)
    assert main(["portfolio", "--output-root", str(root)]) == 0
    assert (root / "portfolio" / "index.html").is_file()
    assert (root / "portfolio" / "portfolio.json").is_file()

