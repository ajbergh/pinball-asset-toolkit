"""Small local web UI: VPMU machine picker, editable search URLs, run status and gallery.

The server binds to loopback only, serves a single self-contained page and keeps
its per-machine state in a working directory (default ``cache/ui``). Live HTTP
still goes through ``PublicClient`` with the saved approved-host list, robots
checks, rate limits and the network opt-in flag; nothing is bypassed.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import yaml
from PIL import Image, ImageDraw

from pinball_assets.acquisition import acquire_images, import_downloads, live_discover
from pinball_assets.core import process
from pinball_assets.discovery import normalize_url, write_discovery
from pinball_assets.geometry import rectify, write_rectification
from pinball_assets.http import PublicClient
from pinball_assets.machines import all_machines, load_stern_spike3, stern_spike3_summary
from pinball_assets.paths import working_root
from pinball_assets.quality import analyze, write_quality
from pinball_assets.vpmu import REPO_URL, load_snapshot

LOOPBACK = {"127.0.0.1", "localhost", "::1"}
HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$")
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp", ".gif"}
IMAGE_SEED_SUFFIXES = IMAGE_SUFFIXES
GRID_STEP = 100
GRID_MAX_WIDTH = 1200


def default_state_dir() -> Path:
    return working_root() / "cache" / "ui"


def default_output_root() -> Path:
    return working_root() / "output"


def state_path(state_dir: Path, machine_id: str) -> Path:
    return state_dir / f"{machine_id}.yaml"


def _default_config(machine: dict) -> dict:
    return {
        "machine": {"id": machine["id"], "name": machine["title"],
                    "manufacturer": machine["manufacturer"]},
        "source_policy": {"allow_network_downloads": False, "approved_hosts": []},
        "discovery": {"seeds": []},
    }


def load_machine_state(state_dir: Path, machine: dict) -> dict:
    path = state_path(state_dir, machine["id"])
    if not path.is_file():
        return _default_config(machine)
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise TypeError("Saved UI state is not a mapping")
    merged = _default_config(machine)
    merged["machine"].update({k: v for k, v in data.get("machine", {}).items()
                              if k in {"id", "name", "manufacturer", "year"}})
    policy = data.get("source_policy", {}) or {}
    merged["source_policy"] = {
        "allow_network_downloads": bool(policy.get("allow_network_downloads", False)),
        "approved_hosts": list(policy.get("approved_hosts", []) or []),
    }
    seeds = (data.get("discovery", {}) or {}).get("seeds", []) or []
    merged["discovery"] = {"seeds": [seed for seed in seeds if isinstance(seed, dict) and seed.get("url")]}
    return merged


def _split_lines(value) -> list[str]:
    if isinstance(value, str):
        value = value.splitlines()
    return [str(item).strip() for item in (value or []) if str(item).strip()]


def _seed(url: str) -> dict:
    path = urlsplit(url).path.lower()
    if path.endswith(tuple(IMAGE_SEED_SUFFIXES)):
        return {"url": url, "kind": "image"}
    return {"url": url}


def save_machine_state(state_dir: Path, machine: dict, payload: dict) -> dict:
    """Validate service-url/host edits and persist the per-machine UI working config."""
    urls = _split_lines(payload.get("search_urls"))
    seeds = []
    for raw in urls:
        url = normalize_url(raw)
        if url not in [seed["url"] for seed in seeds]:
            seeds.append(_seed(url))
    hosts = []
    for raw in _split_lines(payload.get("approved_hosts")):
        host = raw.casefold()
        if not HOST_RE.fullmatch(host):
            raise ValueError(f"Invalid host name: {raw!r}")
        if host not in hosts:
            hosts.append(host)
    machine_cfg = {"id": machine["id"], "name": machine["title"],
                   "manufacturer": machine["manufacturer"]}
    year = payload.get("year")
    if year not in (None, ""):
        try:
            year_value = int(year)
        except (TypeError, ValueError):
            raise ValueError("Year must be an integer between 1900 and 2100") from None
        if not 1900 <= year_value <= 2100:
            raise ValueError("Year must be an integer between 1900 and 2100")
        machine_cfg["year"] = year_value
    config = {
        "machine": machine_cfg,
        "source_policy": {
            "allow_network_downloads": bool(payload.get("allow_network")),
            "approved_hosts": hosts,
        },
        "discovery": {"seeds": seeds},
    }
    state_dir.mkdir(parents=True, exist_ok=True)
    path = state_path(state_dir, machine["id"])
    temporary = path.with_suffix(".tmp")
    temporary.write_text(yaml.safe_dump(config, sort_keys=False, allow_unicode=True),
                         encoding="utf-8")
    temporary.replace(path)
    return config


def config_view(config: dict) -> dict:
    return {
        "search_urls": [seed["url"] for seed in config["discovery"]["seeds"]],
        "approved_hosts": list(config["source_policy"].get("approved_hosts", [])),
        "allow_network": bool(config["source_policy"].get("allow_network_downloads")),
        "year": config["machine"].get("year"),
    }


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def workspace_dir(output_root: Path, machine_id: str) -> Path:
    return output_root / machine_id


def list_outputs(folder: Path) -> list[dict]:
    """Collected assets in the machine workspace with their pipeline state."""
    metadata = folder / "metadata"
    assets = _read(metadata / "assets.json") or []
    quality_data = _read(metadata / "quality.json") or {}
    quality = {entry["id"]: entry for entry in quality_data.get("assets", [])}
    rectification = _read(metadata / "rectification.json") or {}
    rectified = {entry["id"]: entry for entry in rectification.get("assets", [])
                 if entry.get("status") == "rectified"}
    hosts: dict[str, str] = {}
    for record in _read(metadata / "acquisition.json") or []:
        if record.get("sha256") and record.get("status") in {"downloaded", "cached"}:
            hosts[record["sha256"]] = urlsplit(record["url"]).hostname or ""
    entries = []
    for asset in assets:
        metrics = quality.get(asset["id"], {})
        rect = rectified.get(asset["id"])
        entries.append({
            "id": asset["id"],
            "sha256": asset["sha256"],
            "width": asset["width"],
            "height": asset["height"],
            "edition": asset.get("edition", "unverified"),
            "license": asset.get("license", "unknown"),
            "host": hosts.get(asset["sha256"], "local"),
            "original": asset["original"],
            "processed": asset.get("processed"),
            "rectified": rect["output"] if rect else None,
            "sharpness": metrics.get("sharpness"),
            "representative": metrics.get("representative"),
            "cluster": metrics.get("cluster"),
        })
    entries.sort(key=lambda item: (-(item["width"] * item["height"]), item["id"]))
    return entries


def _trim_records(records: list[dict]) -> list[dict]:
    return [
        {"url": record.get("url"), "status": record.get("status"),
         "error": record.get("error"), "bytes": record.get("bytes")}
        for record in records
    ]


def run_job(machine: dict, action: str, limit: int, state_dir: Path, output_root: Path,
            client_factory=None) -> dict:
    """Execute discover/download/process for the saved machine state."""
    if action not in {"discover", "download", "process"}:
        raise ValueError("Unknown action")
    config = load_machine_state(state_dir, machine)
    folder = workspace_dir(output_root, machine["id"])
    result = {"ok": True, "action": action, "errors": [], "records": [], "summary": {},
              "outputs": list_outputs(folder)}
    hosts = config["source_policy"].get("approved_hosts", [])
    if action in {"discover", "download"}:
        if not config["discovery"]["seeds"]:
            result["ok"] = False
            result["errors"].append({"url": "", "error": "Add at least one search URL, then save."})
            return result
        if not config["source_policy"].get("allow_network_downloads"):
            result["ok"] = False
            result["errors"].append({
                "url": "",
                "error": "Network downloads are disabled: tick the opt-in box and save first.",
            })
            return result
        client = client_factory(config) if client_factory else PublicClient(hosts)
    if action == "discover":
        catalog, errors = live_discover(config, client, folder)
        write_discovery(folder, catalog, replace=False)
        result["errors"] = errors
        result["summary"] = {
            "candidates": len(catalog["candidates"]),
            "images": sum(1 for c in catalog["candidates"] if c["kind"] == "image"),
        }
        result["ok"] = not errors
        return result
    if action == "download":
        catalog = _read(folder / "metadata" / "discovery.json")
        if catalog is None:
            result["ok"] = False
            result["errors"].append({"url": "", "error": "Run Discover before Download."})
            return result
        if limit < 1:
            raise ValueError("Download limit must be a positive integer")
        records = acquire_images(folder, catalog, client, limit=limit)
        added = import_downloads(folder)
        processed = process(folder)
        quality = analyze(folder)
        write_quality(folder, quality)
        failures = [record for record in records if record.get("status") == "failed"]
        result["records"] = _trim_records(records)
        result["errors"] = [{"url": r.get("url"), "error": r.get("error")} for r in failures]
        result["summary"] = {
            "attempted": sum(1 for r in records if r.get("status") != "cached"),
            "cached": sum(1 for r in records if r.get("status") == "cached"),
            "imported": added,
            "processed": processed,
            "quality": quality["summary"],
        }
        result["ok"] = not failures
        result["outputs"] = list_outputs(folder)
        return result
    processed = process(folder)
    if (folder / "metadata" / "assets.json").is_file():
        quality = analyze(folder)
        write_quality(folder, quality)
        result["summary"] = {"processed": processed, "quality": quality["summary"]}
    else:
        result["summary"] = {"processed": processed}
    result["outputs"] = list_outputs(folder)
    return result


def _workspace_file(folder: Path, relative: str) -> Path:
    """Resolve a workspace-relative image path, rejecting traversal and other files."""
    if not relative or Path(relative).is_absolute():
        raise ValueError("Image path must be workspace-relative")
    resolved = (folder / relative).resolve()
    root = folder.resolve()
    if root not in resolved.parents:
        raise ValueError("Image path escapes the workspace")
    if resolved.suffix.lower() not in IMAGE_SUFFIXES or not resolved.is_file():
        raise FileNotFoundError(relative)
    return resolved


def grid_overlay(folder: Path, relative: str) -> bytes:
    """Labelled coordinate grid over an asset, for picking rectification landmarks."""
    source = _workspace_file(folder, relative)
    with Image.open(source) as image:
        image.seek(0)
        picture = image.convert("RGB")
    scale = min(1.0, GRID_MAX_WIDTH / picture.width)
    view = picture.resize((max(1, round(picture.width * scale)),
                           max(1, round(picture.height * scale))), Image.Resampling.LANCZOS)
    draw = ImageDraw.Draw(view)
    for x in range(0, picture.width, GRID_STEP):
        sx = round(x * scale)
        draw.line((sx, 0, sx, view.height), fill=(0, 255, 255), width=1)
        draw.text((sx + 2, 2), str(x), fill=(0, 255, 255))
    for y in range(0, picture.height, GRID_STEP):
        sy = round(y * scale)
        draw.line((0, sy, view.width, sy), fill=(255, 255, 0), width=1)
        draw.text((2, sy + 2), str(y), fill=(255, 255, 0))
    stream = BytesIO()
    view.save(stream, format="JPEG", quality=72)
    return stream.getvalue()


def rectify_asset(folder: Path, payload: dict) -> dict:
    """Rectify one asset with operator-supplied corners and return the manifest record."""
    asset_id = payload.get("asset")
    corners = payload.get("corners")
    target = payload.get("target_size")
    if not isinstance(corners, list) or len(corners) != 4:
        raise ValueError("Provide four corner landmarks as [[x, y], [x, y], [x, y], [x, y]]")
    if (not isinstance(target, list) or len(target) != 2
            or not all(isinstance(value, int) and value > 0 for value in target)):
        raise ValueError("target_size must be [width, height] in positive integers")
    result = rectify(folder, {"asset": asset_id, "corners": corners, "target_size": target})
    write_rectification(folder, result)
    record = next((entry for entry in result["assets"] if entry["id"] == asset_id), None)
    if record is None:
        raise ValueError("Unknown asset for this machine workspace")
    return {
        "ok": record.get("status") == "rectified",
        "record": record,
        "summary": result["summary"],
        "outputs": list_outputs(folder),
    }


@dataclass
class UiContext:
    machines: dict[str, dict]
    snapshot: dict
    stern_spike3: dict
    state_dir: Path
    output_root: Path
    client_factory: object | None = None


def _first(query: dict, key: str) -> str:
    return (query.get(key) or [""])[0]


def _mime(suffix: str) -> str:
    return {".png": "image/png", ".gif": "image/gif", ".webp": "image/webp",
            ".bmp": "image/bmp", ".tif": "image/tiff",
            ".tiff": "image/tiff"}.get(suffix.lower(), "image/jpeg")


class UiHandler(BaseHTTPRequestHandler):
    server_version = "PinballAssetToolkitUI/0.1"
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        return

    @property
    def context(self) -> UiContext:
        return self.server.context

    def _machine(self, machine_id: str) -> dict:
        machine = self.context.machines.get(machine_id)
        if machine is None:
            raise ValueError(f"Unknown machine: {machine_id!r}")
        return machine

    def _folder(self, machine_id: str) -> Path:
        return workspace_dir(self.context.output_root, self._machine(machine_id)["id"])

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict) -> None:
        self._send(status, json.dumps(payload).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _guarded(self, handler) -> None:
        try:
            handler()
        except FileNotFoundError as exc:
            self._json(404, {"error": f"File not found: {exc}"})
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001 - every failure should reach the page
            self._json(500, {"error": f"{type(exc).__name__}: {exc}"})

    def do_GET(self) -> None:
        parsed = urlsplit(self.path)
        query = parse_qs(parsed.query)
        self._guarded(lambda: self._get(parsed.path, query))

    def do_POST(self) -> None:
        parsed = urlsplit(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        if length > 2_000_000:
            self._json(400, {"error": "Request body too large"})
            return
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except ValueError:
            self._json(400, {"error": "Invalid JSON body"})
            return
        if not isinstance(payload, dict):
            self._json(400, {"error": "JSON body must be an object"})
            return
        self._guarded(lambda: self._post(parsed.path, payload))

    def _get(self, path: str, query: dict) -> None:
        if path == "/":
            self._send(200, page_html().encode("utf-8"), "text/html; charset=utf-8")
            return
        if path == "/api/machines":
            self._json(200, self._machines_payload())
            return
        if path == "/api/machine":
            machine = self._machine(_first(query, "machine"))
            config = load_machine_state(self.context.state_dir, machine)
            self._json(200, self._machine_payload(machine, config))
            return
        if path == "/api/image":
            target = _workspace_file(self._folder(_first(query, "machine")),
                                     _first(query, "path"))
            self._send(200, target.read_bytes(), _mime(target.suffix))
            return
        if path == "/api/grid":
            grid = grid_overlay(self._folder(_first(query, "machine")), _first(query, "path"))
            self._send(200, grid, "image/jpeg")
            return
        self._json(404, {"error": "Not found"})

    def _post(self, path: str, payload: dict) -> None:
        if path == "/api/machine":
            machine = self._machine(str(payload.get("machine", "")))
            config = save_machine_state(self.context.state_dir, machine, payload)
            self._json(200, self._machine_payload(machine, config))
            return
        if path == "/api/run":
            machine = self._machine(str(payload.get("machine", "")))
            action = str(payload.get("action", "discover"))
            try:
                limit = int(payload.get("limit") or 10)
            except (TypeError, ValueError):
                raise ValueError("limit must be an integer") from None
            result = run_job(machine, action, limit, self.context.state_dir,
                             self.context.output_root, self.context.client_factory)
            self._json(200, result)
            return
        if path == "/api/rectify":
            machine = self._machine(str(payload.get("machine", "")))
            folder = workspace_dir(self.context.output_root, machine["id"])
            self._json(200, rectify_asset(folder, payload))
            return
        self._json(404, {"error": "Not found"})

    def _machines_payload(self) -> dict:
        machines = [
            {"id": machine["id"], "title": machine["title"],
             "manufacturer": machine["manufacturer"],
             "platform": machine.get("platform", ""),
             "platform_status": machine.get("platform_status", "confirmed"),
             "release_date": machine.get("release_date"),
             "source": machine.get("source", "VPMU"),
             "entries": len(machine.get("entries", []))}
            for machine in self.context.machines.values()
        ]
        return {"machines": machines, "snapshot": self.context.snapshot,
                "stern_spike3": self.context.stern_spike3, "source": REPO_URL}

    def _machine_payload(self, machine: dict, config: dict) -> dict:
        folder = workspace_dir(self.context.output_root, machine["id"])
        return {
            "machine": {
                "id": machine["id"], "title": machine["title"],
                "manufacturer": machine["manufacturer"],
                "platform": machine.get("platform", ""),
                "platform_status": machine.get("platform_status", "confirmed"),
                "release_date": machine.get("release_date"),
                "game_url": machine.get("game_url"),
                "source": machine.get("source", "VPMU"),
                "entries": machine.get("entries", []),
                "evidence": machine.get("evidence", []),
                "note": machine.get("note"),
            },
            "config": config_view(config),
            "workspace": f"output/{machine['id']}",
            "outputs": list_outputs(folder),
        }


def create_server(*, state_dir: Path | None = None, output_root: Path | None = None,
                  client_factory=None, host: str = "127.0.0.1", port: int = 8000,
                  snapshot_path: Path | None = None,
                  stern_spike3_path: Path | None = None) -> ThreadingHTTPServer:
    """Build the loopback UI server; pass a client_factory to stub live HTTP in tests."""
    if host not in LOOPBACK:
        raise ValueError("The UI server binds to loopback addresses only")
    snapshot = load_snapshot(snapshot_path)
    curated = load_stern_spike3(stern_spike3_path)
    context = UiContext(
        machines={machine["id"]: machine
                  for machine in all_machines(snapshot, curated)},
        snapshot={key: snapshot[key] for key in
                  ("source", "source_url", "source_sha256", "fetched_at", "counts")},
        stern_spike3=stern_spike3_summary(curated),
        state_dir=state_dir or default_state_dir(),
        output_root=output_root or default_output_root(),
        client_factory=client_factory,
    )
    server = ThreadingHTTPServer((host, port), UiHandler)
    server.daemon_threads = True
    server.context = context
    return server


STYLE = """
body{font-family:system-ui,sans-serif;margin:0;background:#14171c;color:#e8eaed}
header{padding:16px 24px 0}
h1{font-size:1.25rem;margin:0 0 4px}
h2{font-size:1rem;margin:0 0 8px}
#snapshot{color:#9aa4b1;font-size:.78rem;margin:0 0 8px}
#machine-info{font-size:.8rem;color:#b6c0cc}
.panel{margin:12px 24px;padding:14px 16px;background:#1b2129;border-radius:8px;
display:flex;flex-direction:column;gap:8px}
label{display:flex;flex-direction:column;gap:4px;font-size:.82rem;color:#b6c0cc}
label.inline{flex-direction:row;align-items:center;gap:6px;color:#e8eaed}
input,select,textarea{background:#10141a;color:#e8eaed;border:1px solid #2c3540;border-radius:4px;
padding:6px 8px;font-family:inherit;font-size:.85rem}
textarea{resize:vertical;font-family:ui-monospace,Consolas,monospace}
.buttons{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
button{background:#2b5d9c;color:#fff;border:0;border-radius:4px;padding:8px 14px;cursor:pointer;
font-size:.85rem}
button:disabled{opacity:.5;cursor:wait}
.log{background:#10141a;border-radius:6px;padding:10px;font-family:ui-monospace,Consolas,monospace;
font-size:.78rem;white-space:pre-wrap;overflow-wrap:anywhere;min-height:2em;max-height:260px;
overflow:auto}
.log.error{color:#ff8a80;border:1px solid #5c2b2b}
.gallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:12px}
.card{background:#10141a;border-radius:6px;padding:8px;display:flex;flex-direction:column;gap:6px}
.card img{width:100%;height:150px;object-fit:contain;background:#05070a;border-radius:4px}
.meta{font-size:.72rem;color:#b6c0cc;overflow-wrap:anywhere}
.badge{font-size:.68rem;border-radius:4px;padding:2px 6px;background:#27303b;color:#c7d2de;
align-self:flex-start}
.badge.ok{background:#1c3323;color:#7bd88f}
.badge.warn{background:#3a2c1a;color:#ffb74d}
#grid{max-width:100%;border-radius:6px;border:1px solid #2c3540}
"""

SCRIPT = r"""
const state = { machines: [], snapshot: null, outputs: [] };
const $ = (id) => document.getElementById(id);

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
  };
  const response = await fetch(path, options);
  let data = { error: 'Invalid server response' };
  try { data = await response.json(); } catch (err) { /* keep fallback */ }
  if (!response.ok) { throw new Error(data.error || ('HTTP ' + response.status)); }
  return data;
}

function setLog(lines, isError) {
  const box = $('log');
  box.textContent = '';
  box.className = 'log' + (isError ? ' error' : '');
  lines.forEach((line) => {
    const row = document.createElement('div');
    row.textContent = line;
    box.appendChild(row);
  });
}

function updateGrid() {
  const entry = state.outputs.find((item) => item.id === $('rect-asset').value);
  const image = $('grid');
  if (entry && entry.processed) {
    image.src = '/api/grid?machine=' + encodeURIComponent($('machine').value)
      + '&path=' + encodeURIComponent(entry.processed);
    image.hidden = false;
  } else {
    image.hidden = true;
    image.removeAttribute('src');
  }
}

function renderOutputs(outputs) {
  state.outputs = outputs || [];
  $('count').textContent = String(state.outputs.length);
  const gallery = $('gallery');
  gallery.textContent = '';
  const rectSelect = $('rect-asset');
  const previous = rectSelect.value;
  rectSelect.textContent = '';
  state.outputs.forEach((entry) => {
    const card = document.createElement('article');
    card.className = 'card';
    const image = document.createElement('img');
    const relative = entry.rectified || entry.processed || entry.original;
    image.src = '/api/image?machine=' + encodeURIComponent($('machine').value)
      + '&path=' + encodeURIComponent(relative);
    image.loading = 'lazy';
    image.alt = entry.id;
    card.appendChild(image);
    const meta = document.createElement('div');
    meta.className = 'meta';
    meta.textContent = entry.id.slice(0, 8) + ' · ' + entry.width + 'x' + entry.height
      + ' · ' + entry.host
      + (entry.sharpness ? ' · sharpness ' + entry.sharpness : '');
    card.appendChild(meta);
    const badges = [];
    if (entry.rectified) { badges.push(['badge ok', 'rectified']); }
    if (entry.representative === true) { badges.push(['badge', 'representative']); }
    if (entry.license === 'unknown') { badges.push(['badge warn', 'licence unknown']); }
    badges.forEach((pair) => {
      const badge = document.createElement('span');
      badge.className = pair[0];
      badge.textContent = pair[1];
      card.appendChild(badge);
    });
    gallery.appendChild(card);
    const option = document.createElement('option');
    option.value = entry.id;
    option.textContent = entry.id.slice(0, 8) + ' · ' + entry.width + 'x' + entry.height;
    rectSelect.appendChild(option);
  });
  if (previous && state.outputs.some((entry) => entry.id === previous)) {
    rectSelect.value = previous;
  }
  updateGrid();
}

function payload(extra) {
  return Object.assign({
    machine: $('machine').value,
    search_urls: $('urls').value,
    approved_hosts: $('hosts').value,
    allow_network: $('allow').checked,
    year: $('year').value
  }, extra || {});
}

async function selectMachine(id) {
  if (!id) { return; }
  try {
    const data = await api('/api/machine?machine=' + encodeURIComponent(id));
    $('year').value = data.config.year === null || data.config.year === undefined
      ? '' : data.config.year;
    $('urls').value = data.config.search_urls.join('\n');
    $('hosts').value = data.config.approved_hosts.join('\n');
    $('allow').checked = Boolean(data.config.allow_network);
    $('machine-info').textContent = data.machine.title + ' · ' + data.machine.manufacturer
      + (data.machine.platform ? ' · ' + data.machine.platform
        + (data.machine.platform_status === 'unconfirmed' ? ' (unconfirmed)' : '') : '')
      + (data.machine.entries.length
        ? ' · ' + data.machine.entries.length + ' VPMU set(s)' : '')
      + (data.machine.release_date ? ' · released ' + data.machine.release_date : '')
      + ' · workspace ' + data.workspace;
    renderOutputs(data.outputs);
    const lines = ['Loaded ' + data.machine.title + '. Workspace ' + data.workspace + '.'];
    if (data.machine.platform_status === 'unconfirmed') {
      lines.push('Platform note: ' + (data.machine.note
        || data.machine.platform + ' is not confirmed by a published source for this title.'));
    }
    (data.machine.evidence || []).forEach((item) => {
      lines.push('Platform source: "' + item.quote + '" (' + item.url + ')');
    });
    setLog(lines);
  } catch (err) {
    setLog(['Error: ' + err.message], true);
  }
}
"""

SCRIPT += r"""
async function save() {
  try {
    const data = await api('/api/machine', payload());
    $('urls').value = data.config.search_urls.join('\n');
    $('hosts').value = data.config.approved_hosts.join('\n');
    renderOutputs(data.outputs);
    setLog(['Saved: ' + data.config.search_urls.length + ' URL(s), '
      + data.config.approved_hosts.length + ' approved host(s), network '
      + (data.config.allow_network ? 'enabled' : 'disabled') + '.']);
    return true;
  } catch (err) {
    setLog(['Error: ' + err.message], true);
    return false;
  }
}

async function run(action) {
  const buttons = ['save', 'discover', 'download', 'process', 'rectify'];
  if (!(await save())) { return; }
  buttons.forEach((id) => { $(id).disabled = true; });
  setLog(['Working: ' + action + ' ...']);
  try {
    const data = await api('/api/run', payload({
      action: action, limit: Number($('limit').value || 10)
    }));
    renderOutputs(data.outputs);
    const lines = [action + (data.ok ? ' finished.' : ' finished with errors.')];
    Object.keys(data.summary || {}).forEach((key) => {
      lines.push(key + ': ' + JSON.stringify(data.summary[key]));
    });
    (data.records || []).forEach((record) => {
      lines.push('  ' + record.status + ' ' + (record.error ? '(' + record.error + ') ' : '')
        + record.url);
    });
    const errors = (data.errors || []).map((entry) =>
      'ERROR ' + (entry.url ? entry.url + ' - ' : '') + entry.error);
    setLog(lines.concat(errors), errors.length > 0 || !data.ok);
  } catch (err) {
    setLog(['Error: ' + err.message], true);
  } finally {
    buttons.forEach((id) => { $(id).disabled = false; });
  }
}
"""

SCRIPT += r"""
async function rectifyNow() {
  const rows = $('corners').value.split(/\n+/).map((line) => line.trim()).filter(Boolean);
  const corners = rows.map((line) => line.split(/[\s,]+/).filter(Boolean).map(Number));
  const valid = corners.length === 4 && corners.every(
    (pair) => pair.length === 2 && pair.every((value) => Number.isFinite(value)));
  if (!valid) {
    setLog(['Corners need four lines of "x,y" numbers, e.g. 120,60'], true);
    return;
  }
  try {
    const data = await api('/api/rectify', {
      machine: $('machine').value,
      asset: $('rect-asset').value,
      corners: corners,
      target_size: [Number($('tw').value), Number($('th').value)]
    });
    renderOutputs(data.outputs);
    if (data.ok && data.record) {
      setLog(['Rectified ' + data.record.id + ' -> ' + data.record.output
        + ' (reprojection ' + data.record.reprojection_error_px + ' px)']);
    } else {
      const reason = data.record && data.record.reason ? data.record.reason : 'unknown reason';
      setLog(['Rectify refused: ' + reason], true);
    }
  } catch (err) {
    setLog(['Error: ' + err.message], true);
  }
}

async function init() {
  $('machine').addEventListener('change', (event) => selectMachine(event.target.value));
  $('save').addEventListener('click', save);
  $('discover').addEventListener('click', () => run('discover'));
  $('download').addEventListener('click', () => run('download'));
  $('process').addEventListener('click', () => run('process'));
  $('rect-asset').addEventListener('change', updateGrid);
  $('rectify').addEventListener('click', rectifyNow);
  const data = await api('/api/machines');
  state.machines = data.machines;
  state.snapshot = data.snapshot;
  const select = $('machine');
  select.textContent = '';
  const groups = new Map();
  data.machines.forEach((machine) => {
    const label = machine.manufacturer + (machine.platform ? ' (' + machine.platform
      + (machine.platform_status === 'unconfirmed' ? ', unconfirmed' : '') + ')' : '');
    if (!groups.has(label)) {
      const group = document.createElement('optgroup');
      group.label = label;
      groups.set(label, group);
      select.appendChild(group);
    }
    const option = document.createElement('option');
    option.value = machine.id;
    option.textContent = machine.title + (machine.entries
      ? ' · ' + machine.entries + (machine.entries === 1 ? ' set' : ' sets') : '');
    groups.get(label).appendChild(option);
  });
  const snapshot = data.snapshot || {};
  const counts = snapshot.counts || {};
  const curated = data.stern_spike3 || {};
  const curatedCount = data.machines.length - (counts.machines || data.machines.length);
  $('snapshot').textContent = 'Machine list: ' + data.machines.length + ' machines ('
    + (counts.machines || '?') + ' VPMU, ' + curatedCount + ' Stern SPIKE 3) · '
    + (counts.sets || '?') + ' VPMU sets · VPMU snapshot ' + (snapshot.fetched_at || 'unknown')
    + ' · SPIKE 3 list ' + (curated.fetched_at || 'unknown')
    + ' · ' + (curated.confirmed || 0) + ' confirmed, ' + (curated.unconfirmed || 0) + ' unconfirmed';
  await selectMachine(select.value);
}

init().catch((err) => setLog(['Error: ' + err.message], true));
"""


def page_html() -> str:
    """The single self-contained UI page (inline CSS and JS, no external URLs)."""
    year_label = (
        '<label class="inline">Year (optional, unverified) '
        '<input id="year" type="number" min="1900" max="2100"></label>'
    )
    urls_placeholder = (
        "placeholder=\"https://example.com/machine-page/ (page URLs are scanned for image "
        "links)&#10;https://example.com/images/playfield.jpg (image URLs are downloaded "
        "directly)\""
    )
    allow_label = (
        '<label class="inline"><input id="allow" type="checkbox"> Allow network downloads '
        "(opt-in; robots.txt, rate limits and approved hosts still apply)</label>"
    )
    limit_label = (
        '<label class="inline">limit <input id="limit" type="number" value="10" min="1" '
        'max="500"></label>'
    )
    corners_label = (
        '<label>Corners (one "x,y" per line, clockwise or counter-clockwise)'
        '<textarea id="corners" rows="4" spellcheck="false" '
        'placeholder="120,60&#10;520,40&#10;560,420&#10;80,440"></textarea></label>'
    )
    target_width = (
        '<label class="inline">target width '
        '<input id="tw" type="number" min="1" value="400"></label>'
    )
    target_height = (
        '<label class="inline">target height '
        '<input id="th" type="number" min="1" value="500"></label>'
    )
    log_panel = (
        '<section class="panel"><h2>Status and errors</h2>'
        '<div id="log" class="log"></div></section>'
    )
    return "\n".join([
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>Pinball Asset Toolkit</title>",
        f"<style>{STYLE}</style></head><body>",
        "<header><h1>Pinball Asset Toolkit</h1>",
        '<p id="snapshot">loading machine list…</p></header>',
        '<section class="panel">',
        "<h2>1. Machine (VPMU supported list + Stern SPIKE 3 releases)</h2>",
        '<label>Machine <select id="machine"></select></label>',
        '<span id="machine-info"></span>',
        year_label,
        "</section>",
        '<section class="panel">',
        "<h2>2. URLs to search for images (one per line, editable)</h2>",
        f'<textarea id="urls" rows="6" spellcheck="false" {urls_placeholder}></textarea>',
        "<h2>Approved hosts (one per line)</h2>",
        '<textarea id="hosts" rows="3" spellcheck="false" placeholder="example.com"></textarea>',
        allow_label,
        '<div class="buttons">',
        '<button id="save">Save</button>',
        '<button id="discover">Discover images</button>',
        limit_label,
        '<button id="download">Download</button>',
        '<button id="process">Process &amp; analyze</button>',
        "</div></section>",
        log_panel,
        '<section class="panel"><h2>3. Collected images (<span id="count">0</span>)</h2>',
        '<div id="gallery" class="gallery"></div></section>',
        '<section class="panel"><h2>4. Rectify one asset (operator landmarks)</h2>',
        '<label>Asset <select id="rect-asset"></select></label>',
        '<img id="grid" alt="selected asset with coordinate grid" hidden>',
        corners_label,
        '<div class="buttons">',
        target_width,
        target_height,
        '<button id="rectify">Rectify</button>',
        "</div></section>",
        f"<script>{SCRIPT}</script>",
        "</body></html>",
    ]) + "\n"
