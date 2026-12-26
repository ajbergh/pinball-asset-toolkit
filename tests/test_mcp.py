"""Phase 11 MCP service: stdio JSON-RPC tools over bounded machine workspaces."""

import io
import json
import sys

import pytest
from PIL import Image, ImageDraw

from pinball_assets.cli import main
from pinball_assets.core import ingest, process
from pinball_assets.geometry import rectify, write_rectification
from pinball_assets.manifests import write_manifests
from pinball_assets.mcp import McpService, serve_stdio
from pinball_assets.parts import export_parts, write_parts
from pinball_assets.quality import analyze, write_quality
from pinball_assets.ui import save_machine_state
from pinball_assets.vpmu import find_machine

CONFIG = {"machine": {"id": "godzilla", "name": "Godzilla", "manufacturer": "Stern",
                      "year": 2021, "editions": ["Pro", "Premium", "Limited Edition"]}}
QUAD = [(60, 50), (180, 50), (180, 140), (60, 140)]
CATALOG = {
    "schema_version": 1,
    "machine": CONFIG["machine"],
    "candidates": [
        {"url": "https://example.org/a.jpg", "kind": "image", "permission": "unknown",
         "sources": [{"page_url": "https://example.org/gallery", "edition": "Premium",
                      "evidence": "img src", "priority": 50, "observed_at": "t0"}]},
        {"url": "https://cdn.example.net/b.jpg", "kind": "image", "permission": "unknown",
         "sources": []},
        {"url": "https://example.org/manual.pdf", "kind": "document", "permission": "unknown",
         "sources": []},
    ],
}


def scene():
    image = Image.new("RGB", (200, 180), (25, 25, 25))
    ImageDraw.Draw(image).rectangle((60, 50, 180, 140), fill=(190, 40, 40))
    return image


@pytest.fixture
def mcp(tmp_path):
    source = tmp_path / "samples"
    source.mkdir()
    scene().save(source / "playfield.png")
    folder = tmp_path / "output" / "godzilla"
    assert ingest(folder, source) == 1
    asset_id = json.loads((folder / "metadata" / "assets.json").read_text(encoding="utf-8"))[0]["id"]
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
    write_manifests(folder, CONFIG)
    (folder / "metadata" / "discovery.json").write_text(
        json.dumps(CATALOG, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (folder / "metadata" / "acquisition.json").write_text(json.dumps([
        {"url": "https://example.org/a.jpg", "status": "downloaded", "sha256": "x" * 64},
        {"url": "https://example.org/manual.pdf", "status": "failed", "error": "boom"},
    ]), encoding="utf-8")
    state_dir = tmp_path / "state"
    save_machine_state(state_dir, find_machine("godzilla"), {
        "search_urls": "https://example.org/gallery\n", "approved_hosts": "example.org\n",
        "allow_network": True, "year": ""})
    return McpService(output_root=tmp_path / "output", state_dir=state_dir), asset_id


def call(service, name, arguments=None, request_id=1):
    response = service.handle({"jsonrpc": "2.0", "id": request_id, "method": "tools/call",
                               "params": {"name": name, "arguments": arguments or {}}})
    result = response["result"]
    text = result["content"][0]["text"]
    if result.get("isError"):
        return None, text
    return json.loads(text), None
def test_initialize_ping_and_notification(mcp):
    service, _ = mcp
    response = service.handle({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                   "clientInfo": {"name": "test"}},
    })
    result = response["result"]
    assert result["protocolVersion"] == "2024-11-05"
    assert result["capabilities"] == {"tools": {"listChanged": False}}
    assert result["serverInfo"]["name"] == "pinball-asset-toolkit"
    assert service.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert service.handle({"jsonrpc": "2.0", "id": 2, "method": "ping"}) == {
        "jsonrpc": "2.0", "id": 2, "result": {}}
    unknown_version = service.handle({
        "jsonrpc": "2.0", "id": 3, "method": "initialize",
        "params": {"protocolVersion": "1999-01-01"}})
    assert unknown_version["result"]["protocolVersion"] == "2025-06-18"


def test_tools_list_describes_read_only_tools(mcp):
    service, _ = mcp
    tools = service.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
    assert {tool["name"] for tool in tools} == {
        "list_machines", "machine_status", "list_assets", "inspect_asset",
        "acquisition_report", "list_candidates", "get_manifest", "list_workspaces",
    }
    for tool in tools:
        assert tool["description"]
        schema = tool["inputSchema"]
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert "path" not in json.dumps(schema).lower()


def test_list_machines_and_workspace_counts(mcp):
    service, _ = mcp
    data, error = call(service, "list_machines")
    assert error is None
    assert data["count"] == 56
    by_id = {machine["id"]: machine for machine in data["machines"]}
    assert by_id["godzilla"]["platform"] == "SPIKE 2"
    assert by_id["godzilla"]["entries"] > 0
    assert "images" not in by_id["godzilla"]
    assert by_id["ac-dc-remastered"]["platform_status"] == "confirmed"
    assert by_id["fallout"]["platform_status"] == "unconfirmed"
    with_workspace, error = call(service, "list_machines", {"include_workspace": True})
    assert error is None
    images = {machine["id"]: machine["images"] for machine in with_workspace["machines"]}
    assert images["godzilla"] == 1
    assert images["ac-dc-remastered"] == 0


def test_machine_status_reports_stages_and_config(mcp):
    service, _ = mcp
    data, error = call(service, "machine_status", {"machine": "godzilla"})
    assert error is None
    assert data["workspace"] == "output/godzilla"
    assert data["images"] == 1 and data["rectified"] == 1
    stages = data["stages"]
    for name in ("discovery", "acquisition", "assets", "quality", "rectification", "parts",
                 "asset_manifest", "playfield_map"):
        assert stages[name] is True, name
    assert stages["composite"] is False
    assert stages["browser"] is False
    assert data["config"]["approved_hosts"] == ["example.org"]
    assert data["config"]["allow_network"] is True


def test_list_assets_and_limit_validation(mcp):
    service, asset_id = mcp
    data, error = call(service, "list_assets", {"machine": "godzilla"})
    assert error is None
    assert data["total"] == 1
    assert data["assets"][0]["id"] == asset_id
    for bad, message in ((0, "between 1 and 500"), (501, "between 1 and 500"),
                         ("ten", "must be an integer"), (True, "must be an integer")):
        _, error = call(service, "list_assets", {"machine": "godzilla", "limit": bad})
        assert message in error
def test_inspect_asset_reports_quality_rectification_and_parts(mcp):
    service, asset_id = mcp
    data, error = call(service, "inspect_asset", {"machine": "godzilla", "asset": asset_id})
    assert error is None
    assert data["asset"]["id"] == asset_id
    assert data["quality"]["cluster"] == "c001"
    assert data["quality"]["representative"] is True
    assert data["rectification"]["status"] == "rectified"
    assert data["rectification"]["target_size"] == [120, 90]
    assert len(data["rectification"]["landmarks"]) == 4
    assert [part["category"] for part in data["parts"]] == ["ramp"]
    assert data["files"] == {"original": True, "processed": True, "rectified": True}
    _, error = call(service, "inspect_asset", {"machine": "godzilla", "asset": "nope"})
    assert "Unknown asset" in error
    _, error = call(service, "inspect_asset", {"machine": "godzilla"})
    assert "asset" in error


def test_acquisition_report_uses_saved_approved_hosts(mcp):
    service, _ = mcp
    data, error = call(service, "acquisition_report", {"machine": "godzilla"})
    assert error is None
    assert data["approved_hosts"] == ["example.org"]
    assert data["candidates"] == 3
    assert data["eligible_images"] == 2
    assert data["unapproved_images"] == 1
    assert data["unapproved_hosts"] == ["cdn.example.net"]
    assert data["statuses"] == {"downloaded": 1, "pending": 1}
    assert data["inactive_failures"] == 1


def test_list_candidates_filters_and_status(mcp):
    service, _ = mcp
    data, error = call(service, "list_candidates", {"machine": "godzilla"})
    assert error is None
    assert data["catalog_candidates"] == 3 and data["matching"] == 3
    images, _ = call(service, "list_candidates", {"machine": "godzilla", "kind": "image"})
    assert images["matching"] == 2
    hosted, _ = call(service, "list_candidates", {"machine": "godzilla", "host": "example.org"})
    by_url = {candidate["url"]: candidate for candidate in hosted["candidates"]}
    assert set(by_url) == {"https://example.org/a.jpg", "https://example.org/manual.pdf"}
    assert by_url["https://example.org/a.jpg"]["status"] == "downloaded"
    assert by_url["https://example.org/manual.pdf"]["error"] == "boom"
    limited, _ = call(service, "list_candidates", {"machine": "godzilla", "limit": 1})
    assert len(limited["candidates"]) == 1 and limited["matching"] == 3
    _, error = call(service, "list_candidates", {"machine": "godzilla", "kind": "video"})
    assert "kind" in error


def test_get_manifest_validates_and_reports_missing(mcp):
    service, _ = mcp
    data, error = call(service, "get_manifest", {"machine": "godzilla", "kind": "asset-manifest"})
    assert error is None
    assert data["validated"] is True and data["schema_version"] == 1
    assert data["manifest"]["kind"] == "asset-manifest"
    assert data["manifest"]["summary"] == {"assets": 1}
    playfield, error = call(service, "get_manifest", {"machine": "godzilla",
                                                      "kind": "playfield-map"})
    assert error is None
    assert playfield["manifest"]["placements"][0]["normalized_polygon"]
    _, error = call(service, "get_manifest", {"machine": "godzilla", "kind": "other"})
    assert "asset-manifest" in error
    _, error = call(service, "get_manifest", {"machine": "fallout", "kind": "asset-manifest"})
    assert "manifest" in error


def test_list_workspaces_reports_known_and_unknown_ids(mcp, tmp_path):
    service, _ = mcp
    unknown = tmp_path / "output" / "mystery-workspace"
    (unknown / "metadata").mkdir(parents=True)
    (unknown / "metadata" / "assets.json").write_text("[]", encoding="utf-8")
    data, error = call(service, "list_workspaces")
    assert error is None
    assert data["count"] == 2
    by_machine = {entry["machine"]: entry for entry in data["workspaces"]}
    assert by_machine["godzilla"]["known_machine"] is True
    assert by_machine["godzilla"]["title"] == "Godzilla"
    assert by_machine["godzilla"]["images"] == 1
    assert by_machine["godzilla"]["rectified"] == 1
    assert by_machine["mystery-workspace"]["known_machine"] is False
    assert by_machine["mystery-workspace"]["title"] is None
def test_protocol_errors_and_notifications(mcp):
    service, _ = mcp
    unknown_method = service.handle({"jsonrpc": "2.0", "id": 1, "method": "resources/list"})
    assert unknown_method["error"]["code"] == -32601
    unknown_tool = service.handle({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "write_file", "arguments": {}}})
    assert unknown_tool["error"]["code"] == -32602
    bad_arguments = service.handle({
        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": "list_machines", "arguments": ["not", "an", "object"]}})
    assert bad_arguments["error"]["code"] == -32602
    assert service.handle_line("{not json") == {
        "jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
    assert service.handle({"id": 4, "method": "ping"})["error"]["code"] == -32600
    assert service.handle({"jsonrpc": "2.0", "method": "tools/list"}) is None
    assert service.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/list",
                           "params": []})["error"]["code"] == -32602


def test_machine_ids_are_bounded_to_the_output_root(mcp, tmp_path):
    service, _ = mcp
    outside = tmp_path / "secret"
    (outside / "metadata").mkdir(parents=True)
    (outside / "metadata" / "assets.json").write_text(json.dumps([{
        "id": "leak", "sha256": "y" * 64, "original": "originals/leak.png",
        "width": 10, "height": 10, "edition": "unverified", "license": "unknown",
        "source_paths": [], "processed": None}]), encoding="utf-8")
    for machine in ("../secret", "..\\secret", "", "unknown-machine"):
        for tool in ("machine_status", "list_assets", "inspect_asset",
                     "acquisition_report", "list_candidates", "get_manifest"):
            arguments = {"machine": machine, "kind": "asset-manifest", "asset": "leak"}
            _, error = call(service, tool, arguments)
            assert error is not None, (tool, machine)
            assert "leak" not in error


def test_serve_stdio_round_trip(mcp):
    service, _ = mcp
    lines = [
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2025-06-18"}}),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        "",
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {"name": "list_machines", "arguments": {}}}),
        json.dumps({"jsonrpc": "2.0", "id": 3, "method": "ping"}),
    ]
    output = io.StringIO()
    assert serve_stdio(service, stdin=io.StringIO("\n".join(lines) + "\n"),
                       stdout=output) == 0
    responses = [json.loads(line) for line in output.getvalue().splitlines()]
    assert [response["id"] for response in responses] == [1, 2, 3]
    assert responses[0]["result"]["protocolVersion"] == "2025-06-18"
    payload = json.loads(responses[1]["result"]["content"][0]["text"])
    assert payload["count"] == 56
    assert responses[2]["result"] == {}


def test_cli_mcp_serves_stdio(monkeypatch, tmp_path):
    lines = "\n".join([
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
    ]) + "\n"
    output = io.StringIO()
    monkeypatch.setattr(sys, "stdin", io.StringIO(lines))
    monkeypatch.setattr(sys, "stdout", output)
    assert main(["mcp"]) == 0
    responses = [json.loads(line) for line in output.getvalue().splitlines()]
    assert responses[0]["result"]["serverInfo"]["name"] == "pinball-asset-toolkit"
    assert len(responses[1]["result"]["tools"]) == 8



