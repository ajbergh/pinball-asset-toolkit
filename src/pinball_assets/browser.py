"""Self-contained offline asset browser with link verification.

The generated page uses inline CSS and JS only, references files relative to the
workspace, and is verified link-by-link so it still works after extracting the
published ZIP. Thumbnails are local derived previews; originals are untouched.
"""

from __future__ import annotations

import json
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageFont, ImageOps

from pinball_assets.core import flatten_mode

BROWSER_SCHEMA_VERSION = 1
THUMBNAIL_BOX = (240, 240)
CONTACT_COLUMNS = 4
CONTACT_ROWS = 3
CONTACT_CELL = (248, 190)
CONTACT_IMAGE = (232, 150)
CONTACT_QUALITY = 82
CONTACT_BACKGROUND = (16, 20, 26)
CONTACT_TEXT = (232, 234, 237)
WARNING = "licence unknown - redistribution not approved"
STYLE = """
body{font-family:system-ui,sans-serif;margin:0;background:#14171c;color:#e8eaed}
header,section,main{padding:16px 24px}
h1{font-size:1.3rem;margin:0 0 4px}
.warning{color:#ffb74d}
#dashboard ul{display:flex;flex-wrap:wrap;gap:12px;list-style:none;padding:0;margin:8px 0}
#dashboard li{background:#1f252d;border-radius:6px;padding:8px 12px;font-size:.85rem}
#controls{display:flex;flex-wrap:wrap;gap:12px;align-items:center;background:#1a2027}
#controls input,#controls select{background:#10141a;color:#e8eaed;border:1px solid #2c3540;
padding:6px 8px;border-radius:4px}
main{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:16px}
.card{background:#1f252d;border-radius:8px;padding:12px;display:flex;flex-direction:column;
gap:8px}
.card h2{font-size:.95rem;margin:0;word-break:break-all}
.figures{display:flex;gap:8px}
figure{margin:0;flex:1;text-align:center;font-size:.75rem;color:#9aa4b1}
figure img{max-width:100%;height:auto;border-radius:4px;background:#10141a}
dl{display:grid;grid-template-columns:auto 1fr;gap:2px 8px;font-size:.78rem;margin:0}
dt{color:#9aa4b1}
dd{margin:0}
.badge{font-size:.7rem;border-radius:4px;padding:2px 6px;background:#3a2c1a;color:#ffb74d}
.badge.ok{background:#1c3323;color:#7bd88f}
details{font-size:.78rem}
a{color:#8ab4f8}
"""

SCRIPT = """
(function(){
  var search=document.getElementById('search');
  var edition=document.getElementById('edition-filter');
  var host=document.getElementById('host-filter');
  var onlyRep=document.getElementById('representative-only');
  var cards=Array.prototype.slice.call(document.querySelectorAll('.card'));
  function apply(){
    var query=(search.value||'').toLowerCase();
    cards.forEach(function(card){
      var text=card.getAttribute('data-search')||'';
      var show=query===''||text.indexOf(query)!==-1;
      if(show&&edition.value!=='all'){show=card.getAttribute('data-edition')===edition.value;}
      if(show&&host.value!=='all'){show=card.getAttribute('data-host').split(' ').indexOf(host.value)!==-1;}
      if(show&&onlyRep.checked){show=card.getAttribute('data-representative')==='true';}
      card.style.display=show?'':'none';
    });
  }
  [search,edition,host,onlyRep].forEach(function(el){el.addEventListener('input',apply);});
})();
"""


class LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links: list[str] = []
        self.external: list[str] = []

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key in {"src", "href", "action"} and value:
                self.links.append(value)
                if "://" in value or value.startswith("//"):
                    self.external.append(value)


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _thumbnail(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as image:
        image.seek(0)
        thumb = flatten_mode(ImageOps.exif_transpose(image))
        thumb.thumbnail(THUMBNAIL_BOX, Image.Resampling.LANCZOS)
        thumb.save(target, format="PNG")


def _contact_sheet(items: list[tuple[str, int, int, Path]], target: Path) -> None:
    """Compose one contact-sheet JPEG from (asset id, width, height, source) items."""
    columns = min(CONTACT_COLUMNS, max(1, len(items)))
    rows = max(1, (len(items) + CONTACT_COLUMNS - 1) // CONTACT_COLUMNS)
    cell_w, cell_h = CONTACT_CELL
    sheet = Image.new("RGB", (columns * cell_w, rows * cell_h), CONTACT_BACKGROUND)
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default()
    for index, (asset_id, width, height, source) in enumerate(items):
        left = (index % CONTACT_COLUMNS) * cell_w
        top = (index // CONTACT_COLUMNS) * cell_h
        with Image.open(source) as image:
            image.seek(0)
            preview = flatten_mode(ImageOps.exif_transpose(image)).convert("RGB")
            preview.thumbnail(CONTACT_IMAGE, Image.Resampling.LANCZOS)
            offset_x = left + (cell_w - preview.width) // 2
            offset_y = top + 4 + (CONTACT_IMAGE[1] - preview.height) // 2
            sheet.paste(preview, (offset_x, offset_y))
        draw.text((left + 6, top + CONTACT_IMAGE[1] + 12), f"{asset_id[:8]} {width}x{height}",
                  fill=CONTACT_TEXT, font=font)
    target.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(target, format="JPEG", quality=CONTACT_QUALITY)


def _hosts(asset: dict) -> list[str]:
    hosts = {urlsplit(record["url"]).hostname for record in asset.get("source_urls", [])
             if record.get("url")}
    hosts.discard(None)
    if asset.get("source_paths"):
        hosts.add("local")
    return sorted(hosts) or ["unknown"]


def _figure(relative: str, caption: str) -> str:
    return (f'<figure><img src="{escape(relative)}" alt="{escape(caption)}" loading="lazy">'
            f"<figcaption>{escape(caption)}</figcaption></figure>")


def _card(asset: dict, metrics: dict, rectified: dict | None, parts: list[dict],
          thumbnails: dict[str, str]) -> str:
    hosts = _hosts(asset)
    licence = asset.get("license", "unknown")
    badge_class = "badge ok" if licence not in {"unknown", ""} else "badge"
    figures = []
    if "processed" in thumbnails:
        figures.append(_figure(thumbnails["processed"], "Processed (working PNG)"))
    if "original" in thumbnails:
        figures.append(_figure(thumbnails["original"], "Original (unmodified bytes)"))
    details = [f'<li><a href="../{escape(asset["original"])}">original file</a></li>']
    if asset.get("processed"):
        details.append(f'<li><a href="../{escape(asset["processed"])}">processed file</a></li>')
    if rectified:
        details.append(f'<li><a href="../{escape(rectified["output"])}">rectified file</a></li>')
    for part in parts:
        if part.get("output"):
            details.append(
                f'<li><a href="../{escape(part["output"])}">part: {escape(part["category"])}'
                "</a></li>")
    stats = [
        ("Dimensions", f'{asset["width"]} x {asset["height"]}'),
        ("Edition", asset.get("edition", "unverified")),
        ("Licence", licence),
        ("Hosts", ", ".join(hosts)),
        ("Sources", str(len(asset.get("source_paths", [])))),
    ]
    if metrics:
        clipping = (f'{metrics["dark_clip_fraction"]} dark / '
                    f'{metrics["bright_clip_fraction"]} bright')
        cluster = (f'{metrics["cluster"]} ({metrics["duplicate_count"]} member(s))')
        stats += [
            ("Sharpness", str(metrics["sharpness"])),
            ("Clipping", clipping),
            ("Cluster", cluster),
        ]
    if rectified:
        size = rectified["target_size"]
        stats.append(("Rectified", f"{size[0]} x {size[1]}"))
    rows = "".join(f"<dt>{escape(key)}</dt><dd>{escape(value)}</dd>" for key, value in stats)
    warning = "Rights: " + WARNING if licence in {"unknown", ""} else "Rights recorded"
    search_text = " ".join([asset["id"], asset["sha256"][:12], *hosts,
                            asset.get("edition", ""), licence]).lower()
    return (
        f'<article class="card" data-id="{escape(asset["id"])}" '
        f'data-edition="{escape(asset.get("edition", "unverified"))}" '
        f'data-host="{escape(" ".join(hosts))}" data-license="{escape(licence)}" '
        f'data-cluster="{escape(metrics["cluster"] if metrics else "")}" '
        f'data-representative="{"true" if metrics and metrics.get("representative") else "false"}" '
        f'data-search="{escape(search_text)}">'
        f'<h2>{escape(asset["id"])} <span class="{badge_class}">{escape(warning)}</span></h2>'
        f'<div class="figures">{"".join(figures)}</div>'
        f"<dl>{rows}</dl>"
        f'<details><summary>Files and derived outputs</summary><ul>{"".join(details)}</ul>'
        "</details></article>"
    )


def verify_links(folder: Path, html_path: Path, root: Path | None = None) -> dict:
    """Check every src/href: relative, inside ``root`` (default: the workspace) and present."""
    parser = LinkParser()
    parser.feed(html_path.read_text(encoding="utf-8"))
    allowed = (root or folder).resolve()
    broken = list(parser.external)
    checked = 0
    for link in parser.links:
        if link.startswith(("#", "//")) or "://" in link:
            continue
        checked += 1
        target = (html_path.parent / link).resolve()
        if (allowed not in target.parents and target != allowed) or not target.is_file():
            broken.append(link)
    return {"checked": checked, "broken": sorted(set(broken)),
            "external": parser.external}


def _dashboard(quality: dict | None, composite: dict | None, asset_count: int) -> list[str]:
    stats = [("Assets", str(asset_count))]
    if quality:
        summary = quality["summary"]
        stats += [("Clusters", str(summary["clusters"])),
                  ("Near-duplicate assets", str(summary["near_duplicate_assets"])),
                  ("Representatives", str(summary["representatives"]))]
        sharpness = [entry["sharpness"] for entry in quality["assets"]]
        if sharpness:
            stats.append(("Sharpness range", f"{min(sharpness)} - {max(sharpness)}"))
    if composite:
        summary = composite["summary"]
        stats += [("Coverage", f'{round(summary["coverage_fraction"] * 100, 2)}%'),
                  ("Missing pixels", str(summary["missing_pixels"])),
                  ("Overlap pixels", str(summary["overlap_pixels"]))]
    else:
        stats.append(("Coverage", "no composite built"))
    return [f'<li data-stat="{escape(key)}">{escape(key)}: {escape(value)}</li>'
            for key, value in stats]


def build_browser(folder: Path, config: dict) -> dict:
    """Write ``browser/index.html``, thumbnails and ``metadata/browser.json``."""
    metadata = folder / "metadata"
    assets = _read(metadata / "assets.json") or []
    quality = _read(metadata / "quality.json")
    rectification = _read(metadata / "rectification.json") or {}
    parts = (_read(metadata / "parts.json") or {}).get("regions", [])
    composite = _read(metadata / "composite.json")
    metrics = {entry["id"]: entry for entry in (quality or {}).get("assets", [])}
    rectified = {entry["id"]: entry for entry in rectification.get("assets", [])
                 if entry.get("status") == "rectified"}
    browser_dir = folder / "browser"
    browser_dir.mkdir(parents=True, exist_ok=True)
    cards = []
    editions = set()
    hosts = set()
    sheet_items: list[tuple[str, int, int, Path]] = []
    for asset in sorted(assets, key=lambda item: item["sha256"]):
        thumbnails = {}
        sources = {"original": folder / asset["original"]}
        if asset.get("processed"):
            sources["processed"] = folder / asset["processed"]
        for kind, source in sources.items():
            if not source.is_file():
                continue
            target = browser_dir / "thumbs" / f"{asset['id']}-{kind}.png"
            _thumbnail(source, target)
            thumbnails[kind] = f"thumbs/{target.name}"
        sheet_source = sources.get("processed")
        if sheet_source is None or not sheet_source.is_file():
            sheet_source = sources["original"] if sources["original"].is_file() else None
        if sheet_source is not None:
            sheet_items.append((asset["id"], asset["width"], asset["height"], sheet_source))
        own_parts = [region for region in parts
                     if region.get("asset") == asset["id"]
                     and region.get("status") == "exported"]
        cards.append(_card(asset, metrics.get(asset["id"]), rectified.get(asset["id"]),
                           own_parts, thumbnails))
        editions.add(asset.get("edition", "unverified"))
        hosts.update(_hosts(asset))
    sheets_dir = browser_dir / "contact-sheets"
    if sheets_dir.is_dir():
        for stale in sorted(sheets_dir.glob("sheet-*.jpg")):
            stale.unlink()
    contact_sheets = []
    per_sheet = CONTACT_COLUMNS * CONTACT_ROWS
    for number, start in enumerate(range(0, len(sheet_items), per_sheet), start=1):
        relative = f"contact-sheets/sheet-{number:02d}.jpg"
        _contact_sheet(sheet_items[start:start + per_sheet], browser_dir / relative)
        contact_sheets.append(relative)
    sheet_section = ""
    if contact_sheets:
        sheet_links = " ".join(
            f'<a href="{escape(relative)}">sheet {number}</a>'
            for number, relative in enumerate(contact_sheets, start=1))
        sheet_section = (f'<section id="sheets"><h2>Contact sheets</h2>'
                         f"<p>{sheet_links}</p></section>")
    edition_options = ['<option value="all">all editions</option>'] + [
        f'<option value="{escape(value)}">{escape(value)}</option>'
        for value in sorted(editions)]
    host_options = ['<option value="all">all sources</option>'] + [
        f'<option value="{escape(value)}">{escape(value)}</option>'
        for value in sorted(hosts)]
    machine_id = escape(str(config.get("machine", {}).get("id", folder.name)))
    notice = ('<p class="warning">Assets keep their recorded licence. "unknown" means '
              "redistribution is not approved.</p></header>")
    dashboard = "".join(_dashboard(quality, composite, len(assets)))
    page = "\n".join([
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>Asset browser - {machine_id}</title>",
        f"<style>{STYLE}</style></head><body>",
        f"<header><h1>Asset browser: {machine_id}</h1>",
        notice,
        f'<section id="dashboard"><ul>{dashboard}</ul></section>',
        '<section id="controls">',
        '<input id="search" type="search" placeholder="search id, host, edition, licence">',
        f'<select id="edition-filter">{"".join(edition_options)}</select>',
        f'<select id="host-filter">{"".join(host_options)}</select>',
        '<label><input id="representative-only" type="checkbox"> representatives only</label>',
        "</section>",
        sheet_section,
        f"<main>{''.join(cards)}</main>",
        f"<script>{SCRIPT}</script>",
        "</body></html>",
    ]) + "\n"
    html_path = browser_dir / "index.html"
    html_path.write_text(page, encoding="utf-8")
    links = verify_links(folder, html_path)
    if links["broken"]:
        raise ValueError(f"Browser contains broken or unsafe links: {links['broken']}")
    result = {
        "schema_version": BROWSER_SCHEMA_VERSION,
        "machine": {"id": config.get("machine", {}).get("id", folder.name)},
        "page": "browser/index.html",
        "cards": len(cards),
        "contact_sheets": contact_sheets,
        "links": links,
    }
    target = metadata / "browser.json"
    metadata.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(target)
    return result
