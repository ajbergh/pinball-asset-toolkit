"""Multi-machine portfolio: qualification summary and a self-contained overview page.

Phase 12 starts with a reproducible view across every machine workspace under the
output root: what was collected and processed, which stages ran, whether originals
are intact, whether manifests validate, whether the browser and overlays exist,
and which licensing gaps remain. It aggregates existing metadata only and writes
``portfolio/portfolio.json`` plus a self-contained ``portfolio/index.html``.
"""

from __future__ import annotations

import hashlib
import json
from html import escape
from pathlib import Path

from pinball_assets.browser import verify_links
from pinball_assets.core import sha256
from pinball_assets.machines import all_machines
from pinball_assets.manifests import validate_instance

PORTFOLIO_SCHEMA_VERSION = 1
PORTFOLIO_DIR = "portfolio"
MANIFEST_KINDS = ("asset-manifest", "playfield-map")
STYLE = """
:root{--bg:#14171c;--panel:#1b2129;--panel-2:#10141a;--text:#e8eaed;--muted:#9aa4b1;
--line:#2c3540;--accent:#2b5d9c;--ok:#7bd88f;--warn:#ffb74d;--err:#ff8a80}
@media (prefers-color-scheme: light){:root{--bg:#f4f6f9;--panel:#ffffff;--panel-2:#f0f2f6;
--text:#1c2430;--muted:#5b6776;--line:#d4dae2;--accent:#1f5fa8;--ok:#1b7a3a;--warn:#8a5a00;
--err:#b3261e}}
*{box-sizing:border-box}
body{font-family:system-ui,sans-serif;margin:0;background:var(--bg);color:var(--text);line-height:1.4}
header.top{max-width:1200px;margin:0 auto;padding:18px 20px 4px}
h1{font-size:1.3rem;margin:0 0 4px}
h2{font-size:1rem;margin:0}
main{max-width:1200px;margin:0 auto;padding:8px 20px 24px;display:grid;
grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:14px}
.muted{color:var(--muted);font-size:.78rem;margin:0}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px;
display:flex;flex-direction:column;gap:8px}
.card-head{display:flex;justify-content:space-between;gap:8px;align-items:baseline}
.card img{width:100%;max-height:190px;object-fit:contain;background:var(--panel-2);
border-radius:6px}
dl{display:grid;grid-template-columns:auto 1fr;gap:2px 10px;font-size:.78rem;margin:0}
dt{color:var(--muted)}
dd{margin:0;overflow-wrap:anywhere}
.badge{font-size:.68rem;border-radius:4px;padding:2px 6px;border:1px solid var(--line)}
.badge.ok{background:rgba(123,216,143,.18);color:var(--ok);border-color:transparent}
.badge.warn{background:rgba(255,183,77,.18);color:var(--warn);border-color:transparent}
.issues{margin:0;padding-left:18px;font-size:.76rem;color:var(--warn)}
.issues li{overflow-wrap:anywhere}
a{color:var(--accent)}
.links{font-size:.76rem;display:flex;flex-wrap:wrap;gap:10px}
"""


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _manifest(metadata: Path, kind: str) -> dict:
    path = metadata / f"{kind}.v1.json"
    if not path.is_file():
        return {"present": False, "valid": False, "sha256": None, "error": None}
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        return {"present": True, "valid": False, "sha256": digest,
                "error": f"invalid JSON: {exc}"}
    try:
        validate_instance(kind, data)
    except ValueError as exc:
        return {"present": True, "valid": False, "sha256": digest, "error": str(exc)}
    return {"present": True, "valid": True, "sha256": digest, "error": None}
def _thumbnail(folder: Path, quality: dict | None, browser: dict | None) -> str | None:
    if not quality or not browser:
        return None
    representatives = [entry for entry in quality.get("assets", [])
                       if entry.get("representative")]
    if not representatives:
        return None
    best = max(representatives, key=lambda entry: (
        entry["sharpness"], entry["width"] * entry["height"], entry["sha256"]))
    relative = f"browser/thumbs/{best['id']}-processed.png"
    return relative if (folder / relative).is_file() else None


def machine_record(folder: Path, machine: dict | None) -> dict:
    """Qualification record for one machine workspace, derived from existing metadata."""
    metadata = folder / "metadata"
    assets = _read(metadata / "assets.json") or []
    quality = _read(metadata / "quality.json")
    rectification = _read(metadata / "rectification.json")
    parts = _read(metadata / "parts.json")
    composite = _read(metadata / "composite.json")
    browser = _read(metadata / "browser.json")
    overlays = _read(metadata / "overlays.json")
    processed = sum(1 for asset in assets
                    if asset.get("processed") and (folder / asset["processed"]).is_file())
    originals_intact = all(
        (folder / asset["original"]).is_file()
        and sha256(folder / asset["original"]) == asset["sha256"]
        for asset in assets
    )
    licence_unknown = sum(1 for asset in assets
                          if asset.get("license", "unknown") in {"unknown", ""})
    rectified = 0
    if rectification:
        rectified = sum(1 for entry in rectification.get("assets", [])
                        if entry.get("status") == "rectified")
    exported_parts = sum(1 for region in (parts or {}).get("regions", [])
                         if region.get("status") == "exported")
    manifests = {kind: _manifest(metadata, kind) for kind in MANIFEST_KINDS}
    browser_info = {
        "present": browser is not None,
        "cards": (browser or {}).get("cards", 0),
        "contact_sheets": len((browser or {}).get("contact_sheets", [])),
        "broken_links": len((browser or {}).get("links", {}).get("broken", [])),
    }
    overlay_info = {
        "present": overlays is not None,
        "overlays": (overlays or {}).get("summary", {}).get("overlays", 0),
    }
    composite_info = {
        "present": composite is not None,
        "coverage_fraction": (composite or {}).get("summary", {}).get("coverage_fraction"),
    }
    quality_info = {"present": quality is not None}
    if quality:
        summary = quality.get("summary", {})
        quality_info.update({
            "clusters": summary.get("clusters", 0),
            "representatives": summary.get("representatives", 0),
            "near_duplicate_assets": summary.get("near_duplicate_assets", 0),
        })
    issues = []
    if not assets:
        issues.append("no collected assets")
    elif not originals_intact:
        issues.append("original file missing or altered (sha256 mismatch)")
    if assets and processed != len(assets):
        issues.append(f"{len(assets) - processed} asset(s) not processed")
    if quality is None:
        issues.append("no quality report (run analyze)")
    if rectification is None:
        issues.append("no rectification report")
    if parts is None:
        issues.append("no parts report")
    if composite is None:
        issues.append("no composite built")
    for kind, info in manifests.items():
        if not info["present"]:
            issues.append(f"{kind} manifest missing")
        elif not info["valid"]:
            issues.append(f"{kind} manifest invalid: {info['error']}")
    if browser is None:
        issues.append("browser not built")
    elif browser_info["broken_links"]:
        issues.append(f"browser has {browser_info['broken_links']} broken link(s)")
    if overlays is None:
        issues.append("overlays not built")
    if licence_unknown:
        issues.append(f"{licence_unknown} asset(s) with unknown licence "
                      "(redistribution not approved)")
    return {
        "machine": {
            "id": folder.name,
            "known": machine is not None,
            "title": machine["title"] if machine else folder.name,
            "manufacturer": machine["manufacturer"] if machine else None,
            "platform": machine.get("platform", "") if machine else "",
            "platform_status": machine.get("platform_status", "confirmed") if machine else None,
        },
        "assets": len(assets),
        "processed": processed,
        "rectified": rectified,
        "parts_exported": exported_parts,
        "licence_unknown_assets": licence_unknown,
        "originals_intact": originals_intact,
        "quality": quality_info,
        "composite": composite_info,
        "manifests": manifests,
        "browser": browser_info,
        "overlays": overlay_info,
        "thumbnail": _thumbnail(folder, quality, browser),
        "issues": issues,
        "qualified": not issues,
    }
def collect_portfolio(output_root: Path, machines: list[dict] | None = None) -> dict:
    """Qualification records for every machine workspace under ``output_root``."""
    by_id: dict[str, dict] = {}
    for machine in (machines if machines is not None else all_machines()):
        by_id[machine["id"]] = machine
        for alias in machine.get("workspace_aliases", []):
            by_id.setdefault(alias, machine)
    records = []
    if output_root.is_dir():
        for child in sorted(output_root.iterdir()):
            if not child.is_dir() or child.is_symlink():
                continue
            if not (child / "metadata" / "assets.json").is_file():
                continue
            records.append(machine_record(child, by_id.get(child.name)))
    summary = {
        "workspaces": len(records),
        "qualified": sum(1 for record in records if record["qualified"]),
        "assets": sum(record["assets"] for record in records),
        "issues": sum(len(record["issues"]) for record in records),
        "licence_unknown_assets": sum(record["licence_unknown_assets"]
                                      for record in records),
    }
    return {
        "schema_version": PORTFOLIO_SCHEMA_VERSION,
        "generated_by": "pinball-asset-toolkit",
        "root": output_root.name,
        "summary": summary,
        "machines": records,
    }


def _card(record: dict, output_root: Path) -> str:
    machine = record["machine"]
    workspace = output_root / machine["id"]
    badge = ('<span class="badge ok">qualified</span>' if record["qualified"]
             else f'<span class="badge warn">{len(record["issues"])} issue(s)</span>')
    coverage = record["composite"]["coverage_fraction"]
    rows = [
        ("Assets", f'{record["assets"]} ({record["processed"]} processed)'),
        ("Rectified / parts", f'{record["rectified"]} / {record["parts_exported"]}'),
        ("Quality", (f'{record["quality"].get("clusters", 0)} cluster(s), '
                     f'{record["quality"].get("representatives", 0)} representative(s)')
         if record["quality"]["present"] else "not analysed"),
        ("Composite", (f"{round(coverage * 100, 2)}% coverage" if coverage is not None
                       else ("built" if record["composite"]["present"] else "not built"))),
        ("Manifests", ", ".join(
            f'{kind}: {"valid" if info["valid"] else ("invalid" if info["present"] else "missing")}'
            for kind, info in record["manifests"].items())),
        ("Browser", (f'{record["browser"]["cards"]} card(s), '
                     f'{record["browser"]["contact_sheets"]} sheet(s)')
         if record["browser"]["present"] else "not built"),
        ("Overlays", str(record["overlays"]["overlays"]) if record["overlays"]["present"]
         else "not built"),
        ("Originals intact", "yes" if record["originals_intact"] else "no"),
    ]
    stats = "".join(f"<dt>{escape(key)}</dt><dd>{escape(value)}</dd>" for key, value in rows)
    links = []
    if (workspace / "browser" / "index.html").is_file():
        links.append(f'<a href="../{escape(machine["id"])}/browser/index.html">offline browser</a>')
    for kind in MANIFEST_KINDS:
        if (workspace / "metadata" / f"{kind}.v1.json").is_file():
            links.append(f'<a href="../{escape(machine["id"])}/metadata/{kind}.v1.json">'
                         f"{kind}</a>")
    if record["overlays"]["present"]:
        links.append(f'<a href="../{escape(machine["id"])}/metadata/overlays.json">overlays</a>')
    link_row = ('<p class="links">' + " ".join(links) + "</p>") if links else ""
    image = ""
    if record["thumbnail"]:
        image = (f'<img src="../{escape(machine["id"])}/{escape(record["thumbnail"])}" '
                 'alt="representative thumbnail" loading="lazy">')
    issues = ""
    if record["issues"]:
        issues = ('<ul class="issues">' + "".join(
            f"<li>{escape(issue)}</li>" for issue in record["issues"]) + "</ul>")
    subtitle = " · ".join(filter(None, [
        machine["id"], machine.get("manufacturer") or "", machine.get("platform") or "",
        "" if machine["known"] else "unknown machine id",
    ]))
    return (
        f'<article class="card" data-machine="{escape(machine["id"])}">'
        f'<div class="card-head"><h2>{escape(machine["title"])}</h2>{badge}</div>'
        f'<p class="muted">{escape(subtitle)}</p>'
        f"{image}<dl>{stats}</dl>{link_row}{issues}</article>"
    )
def render_portfolio(portfolio: dict, output_root: Path) -> str:
    """Self-contained HTML page for the portfolio (inline CSS, relative links only)."""
    summary = portfolio["summary"]
    headline = (f'{summary["workspaces"]} workspace(s) · {summary["qualified"]} qualified · '
                f'{summary["assets"]} asset(s) · {summary["issues"]} issue(s) · '
                f'{summary["licence_unknown_assets"]} asset(s) with unknown licence')
    cards = "".join(_card(record, output_root) for record in portfolio["machines"])
    if not cards:
        cards = '<p class="muted">No machine workspaces with collected assets yet.</p>'
    return "\n".join([
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>Machine portfolio</title>",
        f"<style>{STYLE}</style></head><body>",
        '<header class="top"><h1>Machine portfolio</h1>',
        f'<p class="muted">{escape(headline)}</p></header>',
        f"<main>{cards}</main>",
        "</body></html>",
    ]) + "\n"


def build_portfolio(output_root: Path | None = None,
                    machines: list[dict] | None = None) -> dict:
    """Collect qualification records, write ``portfolio/index.html`` and ``portfolio.json``."""
    root = Path(output_root) if output_root else Path("output")
    target_dir = root / PORTFOLIO_DIR
    if (target_dir / "metadata" / "assets.json").is_file():
        raise ValueError("Output root has a machine workspace named 'portfolio'; "
                         "cannot write the portfolio there")
    portfolio = collect_portfolio(root, machines)
    target_dir.mkdir(parents=True, exist_ok=True)
    index_path = target_dir / "index.html"
    index_path.write_text(render_portfolio(portfolio, root), encoding="utf-8")
    links = verify_links(root, index_path, root=root)
    if links["broken"]:
        raise ValueError(f"Portfolio contains broken or unsafe links: {links['broken']}")
    portfolio["page"] = f"{PORTFOLIO_DIR}/index.html"
    portfolio["links"] = links
    target = target_dir / "portfolio.json"
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(portfolio, indent=2, sort_keys=True) + "\n",
                         encoding="utf-8")
    temporary.replace(target)
    return portfolio



