"""Read-only Model Context Protocol (MCP) service over stdio.

Implements the MCP stdio transport (newline-delimited JSON-RPC 2.0) with
read-only tools over the bundled machine list and the per-machine workspaces
under the output root: machine list, workspace status, collected assets,
acquisition report, discovery candidates, versioned manifests and per-asset
inspection. No tool accepts a filesystem path: every request is addressed by a
machine id from the machine list and resolved under the output root, so
filesystem access stays bounded. Write operations stay in the CLI and the
loopback UI.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from pinball_assets import __version__
from pinball_assets.curation import acquisition_summary
from pinball_assets.machines import all_machines
from pinball_assets.manifests import validate_instance
from pinball_assets.ui import (
    config_view,
    default_output_root,
    default_state_dir,
    list_outputs,
    load_machine_state,
    machine_workspace,
)

PROTOCOL_VERSION = "2025-06-18"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_NAME = "pinball-asset-toolkit"
DEFAULT_LIMIT = 50
MAX_LIMIT = 500
MANIFEST_KINDS = ("asset-manifest", "playfield-map")
STAGE_FILES = {
    "discovery": "discovery.json",
    "acquisition": "acquisition.json",
    "assets": "assets.json",
    "quality": "quality.json",
    "detection": "detection.json",
    "rectification": "rectification.json",
    "alignment": "alignment.json",
    "parts": "parts.json",
    "composite": "composite.json",
    "asset_manifest": "asset-manifest.v1.json",
    "playfield_map": "playfield-map.v1.json",
    "browser": "browser.json",
    "overlays": "overlays.json",
}
TOOL_DEFINITIONS = [
    {
        "name": "list_machines",
        "description": (
            "List the bundled machine list: VPMU SPIKE 2 machines plus curated Stern SPIKE 3 "
            "releases, with platform status and release date. Set include_workspace to add "
            "the collected image count for each machine workspace."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"include_workspace": {"type": "boolean"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "machine_status",
        "description": (
            "Summarise one machine workspace: collected image count, which pipeline stages "
            "have written metadata (discovery, acquisition, quality, rectification, parts, "
            "composite, manifests, browser, overlays) and the saved UI config."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"machine": {"type": "string"}},
            "required": ["machine"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_assets",
        "description": "List collected assets in a machine workspace with dimensions, host, "
                       "edition, licence, quality summary and rectified state.",
        "inputSchema": {
            "type": "object",
            "properties": {"machine": {"type": "string"},
                           "limit": {"type": "integer", "minimum": 1, "maximum": MAX_LIMIT}},
            "required": ["machine"],
            "additionalProperties": False,
        },
    },
    {
        "name": "inspect_asset",
        "description": "Inspect one asset by id: recorded provenance, quality metrics, "
                       "rectification landmarks/matrix/residual and exported part regions.",
        "inputSchema": {
            "type": "object",
            "properties": {"machine": {"type": "string"}, "asset": {"type": "string"}},
            "required": ["machine", "asset"],
            "additionalProperties": False,
        },
    },
    {
        "name": "acquisition_report",
        "description": "Report the machine's discovery/acquisition state: candidate counts, "
                       "download statuses, unapproved hosts and failures, using the saved "
                       "approved-host list.",
        "inputSchema": {
            "type": "object",
            "properties": {"machine": {"type": "string"}},
            "required": ["machine"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_candidates",
        "description": "List discovery catalog candidates for a machine, optionally filtered "
                       "by kind (image/document/page) or host, with their latest acquisition "
                       "status. Read-only research/search over the saved catalog.",
        "inputSchema": {
            "type": "object",
            "properties": {"machine": {"type": "string"},
                           "kind": {"type": "string", "enum": ["image", "document", "page"]},
                           "host": {"type": "string"},
                           "limit": {"type": "integer", "minimum": 1, "maximum": MAX_LIMIT}},
            "required": ["machine"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_manifest",
        "description": "Return a schema-validated versioned manifest for a machine workspace: "
                       "kind 'asset-manifest' or 'playfield-map'.",
        "inputSchema": {
            "type": "object",
            "properties": {"machine": {"type": "string"},
                           "kind": {"type": "string", "enum": list(MANIFEST_KINDS)}},
            "required": ["machine", "kind"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_workspaces",
        "description": "List every machine workspace under the output root that holds "
                       "collected assets, with image counts and whether the id is in the "
                       "bundled machine list.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]
class McpError(Exception):
    """JSON-RPC protocol error (invalid request, unknown method or bad params)."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _error(request_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


class McpService:
    """Read-only MCP tools bound to an output root and a machine list."""

    def __init__(self, *, output_root: Path | None = None, state_dir: Path | None = None,
                 machines: list[dict] | None = None):
        self.output_root = Path(output_root) if output_root else default_output_root()
        self.state_dir = Path(state_dir) if state_dir else default_state_dir()
        self._machines = {machine["id"]: machine
                          for machine in (machines if machines is not None else all_machines())}
        self._handlers = {
            "list_machines": self._tool_list_machines,
            "machine_status": self._tool_machine_status,
            "list_assets": self._tool_list_assets,
            "inspect_asset": self._tool_inspect_asset,
            "acquisition_report": self._tool_acquisition_report,
            "list_candidates": self._tool_list_candidates,
            "get_manifest": self._tool_get_manifest,
            "list_workspaces": self._tool_list_workspaces,
        }

    # -- protocol ---------------------------------------------------------------

    def tool_specs(self) -> list[dict]:
        return TOOL_DEFINITIONS

    def handle_line(self, line: str) -> dict | None:
        try:
            message = json.loads(line)
        except ValueError:
            return _error(None, -32700, "Parse error")
        return self.handle(message)

    def handle(self, message) -> dict | None:
        if (not isinstance(message, dict) or message.get("jsonrpc") != "2.0"
                or not isinstance(message.get("method"), str)):
            request_id = message.get("id") if isinstance(message, dict) else None
            return _error(request_id, -32600, "Invalid Request")
        method = message["method"]
        request_id = message.get("id")
        params = message.get("params")
        if params is None:
            params = {}
        if "id" not in message:
            return None
        try:
            if not isinstance(params, dict):
                raise McpError(-32602, "Params must be an object")
            if method == "initialize":
                result = self._initialize(params)
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": self.tool_specs()}
            elif method == "tools/call":
                result = self._call_tool(params)
            else:
                raise McpError(-32601, f"Method not found: {method}")
        except McpError as exc:
            return _error(request_id, exc.code, exc.message)
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def _initialize(self, params: dict) -> dict:
        requested = params.get("protocolVersion")
        version = (requested if requested in SUPPORTED_PROTOCOL_VERSIONS else PROTOCOL_VERSION)
        return {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": __version__},
            "instructions": (
                "Read-only pinball research workspace service. Call list_machines first, "
                "then machine_status, list_assets, inspect_asset, acquisition_report, "
                "list_candidates, get_manifest or list_workspaces. Every request is "
                "addressed by machine id and confined to the configured output root."
            ),
        }

    def _call_tool(self, params: dict) -> dict:
        name = params.get("name")
        if not isinstance(name, str) or name not in self._handlers:
            raise McpError(-32602, f"Unknown tool: {name!r}")
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            raise McpError(-32602, "Tool arguments must be an object")
        try:
            data = self._handlers[name](arguments)
        except (ValueError, FileNotFoundError, TypeError, KeyError) as exc:
            text = str(exc).strip("'\"") or type(exc).__name__
            return {"content": [{"type": "text", "text": text}], "isError": True}
        return {"content": [{"type": "text",
                             "text": json.dumps(data, indent=2, sort_keys=True)}]}
    # -- helpers ---------------------------------------------------------------

    def _machine(self, arguments: dict) -> dict:
        machine_id = arguments.get("machine")
        if not isinstance(machine_id, str) or not machine_id:
            raise ValueError("Argument 'machine' is required and must be a machine id")
        machine = self._machines.get(machine_id)
        if machine is None:
            raise ValueError(f"Unknown machine: {machine_id!r}")
        return machine

    def _folder(self, machine: dict) -> Path:
        return machine_workspace(self.output_root, machine)

    def _limit(self, arguments: dict) -> int:
        raw = arguments.get("limit", DEFAULT_LIMIT)
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise TypeError("Argument 'limit' must be an integer")
        if not 1 <= raw <= MAX_LIMIT:
            raise ValueError(f"Argument 'limit' must be between 1 and {MAX_LIMIT}")
        return raw

    def _machine_summary(self, machine: dict) -> dict:
        return {
            "id": machine["id"],
            "title": machine["title"],
            "manufacturer": machine["manufacturer"],
            "platform": machine.get("platform", ""),
            "platform_status": machine.get("platform_status", "confirmed"),
            "source": machine.get("source", "VPMU"),
            "release_date": machine.get("release_date"),
        }

    # -- tools -----------------------------------------------------------------

    def _tool_list_machines(self, arguments: dict) -> dict:
        include_workspace = arguments.get("include_workspace", False)
        if not isinstance(include_workspace, bool):
            raise TypeError("Argument 'include_workspace' must be a boolean")
        machines = []
        for machine in self._machines.values():
            entry = self._machine_summary(machine)
            entry["entries"] = len(machine.get("entries", []))
            if include_workspace:
                entry["images"] = len(list_outputs(self._folder(machine)))
            machines.append(entry)
        return {"count": len(machines), "machines": machines}

    def _tool_machine_status(self, arguments: dict) -> dict:
        machine = self._machine(arguments)
        folder = self._folder(machine)
        metadata = folder / "metadata"
        outputs = list_outputs(folder)
        config = load_machine_state(self.state_dir, machine)
        return {
            "machine": self._machine_summary(machine),
            "workspace": f"output/{folder.name}",
            "images": len(outputs),
            "rectified": sum(1 for entry in outputs if entry.get("rectified")),
            "stages": {name: (metadata / filename).is_file()
                       for name, filename in STAGE_FILES.items()},
            "config": config_view(config),
        }

    def _tool_list_assets(self, arguments: dict) -> dict:
        machine = self._machine(arguments)
        limit = self._limit(arguments)
        folder = self._folder(machine)
        outputs = list_outputs(folder)
        return {
            "machine": machine["id"],
            "workspace": f"output/{folder.name}",
            "total": len(outputs),
            "assets": outputs[:limit],
        }
    def _tool_inspect_asset(self, arguments: dict) -> dict:
        machine = self._machine(arguments)
        asset_id = arguments.get("asset")
        if not isinstance(asset_id, str) or not asset_id:
            raise ValueError("Argument 'asset' is required and must be an asset id")
        folder = self._folder(machine)
        metadata = folder / "metadata"
        assets = _read(metadata / "assets.json") or []
        asset = next((entry for entry in assets if entry.get("id") == asset_id), None)
        if asset is None:
            raise ValueError(f"Unknown asset: {asset_id!r}")
        quality = _read(metadata / "quality.json") or {}
        metrics = next((entry for entry in quality.get("assets", [])
                        if entry.get("id") == asset_id), None)
        rectification = _read(metadata / "rectification.json") or {}
        rectified = next((entry for entry in rectification.get("assets", [])
                          if entry.get("id") == asset_id), None)
        parts = [region for region in (_read(metadata / "parts.json") or {}).get("regions", [])
                 if region.get("asset") == asset_id]
        files = {"original": (folder / asset["original"]).is_file()}
        if asset.get("processed"):
            files["processed"] = (folder / asset["processed"]).is_file()
        if rectified and rectified.get("output"):
            files["rectified"] = (folder / rectified["output"]).is_file()
        return {
            "machine": machine["id"],
            "asset": {
                "id": asset["id"],
                "sha256": asset["sha256"],
                "width": asset["width"],
                "height": asset["height"],
                "edition": asset.get("edition", "unverified"),
                "license": asset.get("license", "unknown"),
                "processed": asset.get("processed"),
                "source_urls": asset.get("source_urls", []),
                "local_source_count": len(asset.get("source_paths", [])),
            },
            "quality": metrics,
            "rectification": rectified,
            "parts": parts,
            "files": files,
        }

    def _tool_acquisition_report(self, arguments: dict) -> dict:
        machine = self._machine(arguments)
        folder = self._folder(machine)
        config = load_machine_state(self.state_dir, machine)
        hosts = config["source_policy"].get("approved_hosts", [])
        summary = acquisition_summary(folder, hosts)
        return {"machine": machine["id"], "approved_hosts": hosts, **summary}

    def _tool_list_candidates(self, arguments: dict) -> dict:
        machine = self._machine(arguments)
        limit = self._limit(arguments)
        kind = arguments.get("kind")
        if kind is not None and kind not in {"image", "document", "page"}:
            raise ValueError("Argument 'kind' must be one of image, document, page")
        host = arguments.get("host")
        if host is not None and (not isinstance(host, str) or not host.strip()):
            raise ValueError("Argument 'host' must be a nonempty host name")
        folder = self._folder(machine)
        catalog = _read(folder / "metadata" / "discovery.json")
        if catalog is None:
            raise ValueError(
                f"No discovery catalog for {machine['id']}: run `pinball-assets discover` first")
        history = _read(folder / "metadata" / "acquisition.json") or []
        latest = {record["url"]: record for record in history}
        candidates = catalog.get("candidates", [])
        filtered = []
        for candidate in candidates:
            if kind is not None and candidate.get("kind") != kind:
                continue
            candidate_host = (candidate.get("url", "").split("://", 1)[-1]
                              .split("/", 1)[0].split(":", 1)[0].lower())
            if host is not None and candidate_host != host.strip().lower():
                continue
            record = latest.get(candidate["url"], {})
            filtered.append({
                "url": candidate["url"],
                "kind": candidate.get("kind"),
                "permission": candidate.get("permission", "unknown"),
                "excluded": bool(candidate.get("excluded")),
                "sources": len(candidate.get("sources", [])),
                "status": record.get("status", "pending"),
                "error": record.get("error"),
            })
        return {
            "machine": machine["id"],
            "catalog_candidates": len(candidates),
            "matching": len(filtered),
            "candidates": filtered[:limit],
        }
    def _tool_get_manifest(self, arguments: dict) -> dict:
        machine = self._machine(arguments)
        kind = arguments.get("kind")
        if kind not in MANIFEST_KINDS:
            raise ValueError("Argument 'kind' must be 'asset-manifest' or 'playfield-map'")
        folder = self._folder(machine)
        path = folder / "metadata" / f"{kind}.v1.json"
        if not path.is_file():
            raise ValueError(
                f"No {kind} for {machine['id']}: run `pinball-assets manifest --config <config>`")
        manifest = json.loads(path.read_text(encoding="utf-8"))
        try:
            validate_instance(kind, manifest)
        except ValueError as exc:
            raise ValueError(f"{kind} failed schema validation: {exc}") from None
        return {
            "machine": machine["id"],
            "kind": kind,
            "path": f"metadata/{kind}.v1.json",
            "schema_version": manifest.get("schema_version"),
            "validated": True,
            "manifest": manifest,
        }

    def _tool_list_workspaces(self, arguments: dict) -> dict:
        workspaces = []
        if self.output_root.is_dir():
            for child in sorted(self.output_root.iterdir()):
                if not child.is_dir() or child.is_symlink():
                    continue
                if not (child / "metadata" / "assets.json").is_file():
                    continue
                outputs = list_outputs(child)
                machine = self._machines.get(child.name)
                workspaces.append({
                    "machine": child.name,
                    "known_machine": machine is not None,
                    "title": machine["title"] if machine else None,
                    "images": len(outputs),
                    "rectified": sum(1 for entry in outputs if entry.get("rectified")),
                })
        return {"count": len(workspaces), "workspaces": workspaces}


def serve_stdio(service: McpService | None = None, stdin=None, stdout=None) -> int:
    """Serve newline-delimited JSON-RPC until stdin closes."""
    service = service or McpService()
    stream_in = stdin or sys.stdin
    stream_out = stdout or sys.stdout
    for raw in stream_in:
        line = raw.strip()
        if not line:
            continue
        response = service.handle_line(line)
        if response is not None:
            stream_out.write(json.dumps(response, sort_keys=True) + "\n")
            stream_out.flush()
    return 0





