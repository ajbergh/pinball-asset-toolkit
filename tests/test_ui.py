"""Local UI: VPMU machine picker state, discover/download jobs, gallery and rectify."""

import io
import json
import threading
from typing import ClassVar
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from PIL import Image

from pinball_assets.core import ingest
from pinball_assets.machines import all_machines, load_stern_spike3
from pinball_assets.ui import (
    config_view,
    create_server,
    grid_overlay,
    list_outputs,
    load_machine_state,
    machine_workspace,
    page_html,
    rectify_asset,
    run_job,
    save_machine_state,
    workspace_dir,
)
from pinball_assets.vpmu import find_machine, snapshot_machines


class FakeClient:
    hosts: ClassVar[set[str]] = {"example.org"}

    def __init__(self, image_bytes=None, content_type="image/jpeg"):
        self.image_bytes = image_bytes
        self.content_type = content_type

    def get(self, url):
        if url.endswith((".jpg", ".jpeg", ".png")):
            if self.image_bytes is not None:
                return self.image_bytes, self.content_type
            stream = io.BytesIO()
            Image.new("RGB", (100, 60), "red").save(stream, format="JPEG")
            return stream.getvalue(), "image/jpeg"
        return b'<img src="/img/a.jpg">', "text/html"

    def fetch(self, url, path):
        body, mime = self.get(url)
        path.write_bytes(body)
        return {"bytes": len(body), "content_type": mime, "final_url": url, "resumed": False}


MACHINE = find_machine("godzilla")


def saved_state(tmp_path, **overrides):
    payload = {"search_urls": "https://example.org/gallery\n", "approved_hosts": "example.org\n",
               "allow_network": True, "year": ""}
    payload.update(overrides)
    return save_machine_state(tmp_path / "state", MACHINE, payload)


def test_save_and_reload_machine_state(tmp_path):
    config = saved_state(
        tmp_path,
        search_urls="https://example.org/gallery\nhttps://example.org/img/a.jpg\n"
                    "https://example.org/gallery\n",
        approved_hosts="Example.org\ncdn.example.net\n",
        year="2021",
    )
    assert config["machine"] == {"id": "godzilla", "name": "Godzilla",
                                 "manufacturer": "Stern", "year": 2021}
    assert [seed["url"] for seed in config["discovery"]["seeds"]] == [
        "https://example.org/gallery", "https://example.org/img/a.jpg"]
    assert config["discovery"]["seeds"][0].get("kind") is None
    assert config["discovery"]["seeds"][1]["kind"] == "image"
    assert config["source_policy"] == {
        "allow_network_downloads": True, "approved_hosts": ["example.org", "cdn.example.net"]}
    reloaded = load_machine_state(tmp_path / "state", MACHINE)
    assert config_view(reloaded) == {
        "search_urls": ["https://example.org/gallery", "https://example.org/img/a.jpg"],
        "approved_hosts": ["example.org", "cdn.example.net"],
        "allow_network": True,
        "year": 2021,
    }


def test_unsaved_machine_defaults_to_offline_empty_state(tmp_path):
    state = load_machine_state(tmp_path / "state", MACHINE)
    assert config_view(state) == {"search_urls": [], "approved_hosts": [],
                                  "allow_network": False, "year": None}
    assert state["machine"] == {"id": "godzilla", "name": "Godzilla", "manufacturer": "Stern"}


@pytest.mark.parametrize("overrides, message", [
    ({"search_urls": "file:///tmp/a.jpg"}, "Expected an HTTP"),
    ({"search_urls": "https://user:pass@example.org/a.jpg"}, "Credentials"),
    ({"approved_hosts": "not a host"}, "Invalid host name"),
    ({"approved_hosts": "example.org/path"}, "Invalid host name"),
    ({"year": "1800"}, "Year must be"),
    ({"year": "soon"}, "Year must be"),
])
def test_invalid_state_is_rejected(tmp_path, overrides, message):
    with pytest.raises(ValueError, match=message):
        saved_state(tmp_path, **overrides)


def test_discover_and_download_flow_fills_gallery(tmp_path):
    state_dir, output_root = tmp_path / "state", tmp_path / "output"
    saved_state(tmp_path)
    factory = lambda config: FakeClient()
    discovered = run_job(MACHINE, "discover", 10, state_dir, output_root, factory)
    assert discovered["ok"] is True
    assert discovered["summary"] == {"candidates": 2, "images": 1}
    downloaded = run_job(MACHINE, "download", 10, state_dir, output_root, factory)
    assert downloaded["ok"] is True
    assert downloaded["summary"]["imported"] == 1
    assert downloaded["summary"]["processed"] == 1
    assert downloaded["records"][0]["status"] == "downloaded"
    outputs = downloaded["outputs"]
    assert len(outputs) == 1
    entry = outputs[0]
    assert (entry["width"], entry["height"]) == (100, 60)
    assert entry["host"] == "example.org"
    assert entry["processed"].startswith("processed/")
    assert entry["sharpness"] > 0
    assert entry["license"] == "unknown"


def test_network_opt_in_url_and_discover_preconditions(tmp_path):
    state_dir, output_root = tmp_path / "state", tmp_path / "output"
    save_machine_state(state_dir, MACHINE, {
        "search_urls": "https://example.org/gallery", "approved_hosts": "example.org",
        "allow_network": False})
    blocked = run_job(MACHINE, "discover", 5, state_dir, output_root,
                      lambda config: FakeClient())
    assert blocked["ok"] is False
    assert "opt-in" in blocked["errors"][0]["error"]
    save_machine_state(state_dir, MACHINE, {
        "search_urls": "", "approved_hosts": "example.org", "allow_network": True})
    empty = run_job(MACHINE, "discover", 5, state_dir, output_root,
                    lambda config: FakeClient())
    assert empty["ok"] is False
    assert "search URL" in empty["errors"][0]["error"]
    save_machine_state(state_dir, MACHINE, {
        "search_urls": "https://example.org/gallery", "approved_hosts": "example.org",
        "allow_network": True})
    early = run_job(MACHINE, "download", 5, state_dir, output_root,
                    lambda config: FakeClient())
    assert early["ok"] is False
    assert "Run Discover" in early["errors"][0]["error"]


def test_failed_download_is_reported_to_the_ui(tmp_path):
    state_dir, output_root = tmp_path / "state", tmp_path / "output"
    saved_state(tmp_path)
    run_job(MACHINE, "discover", 5, state_dir, output_root, lambda config: FakeClient())
    bad = FakeClient(image_bytes=b"<html>not an image</html>", content_type="text/html")
    result = run_job(MACHINE, "download", 5, state_dir, output_root, lambda config: bad)
    assert result["ok"] is False
    assert result["records"][0]["status"] == "failed"
    assert "content type" in result["errors"][0]["error"]
    assert result["outputs"] == []


def test_rectify_asset_via_ui(tmp_path):
    state_dir, output_root = tmp_path / "state", tmp_path / "output"
    saved_state(tmp_path)
    run_job(MACHINE, "discover", 5, state_dir, output_root, lambda config: FakeClient())
    result = run_job(MACHINE, "download", 5, state_dir, output_root,
                     lambda config: FakeClient())
    asset = result["outputs"][0]["id"]
    folder = workspace_dir(output_root, MACHINE["id"])
    rectified = rectify_asset(folder, {
        "asset": asset, "target_size": [90, 54],
        "corners": [[5, 3], [95, 3], [95, 57], [5, 57]]})
    assert rectified["ok"] is True
    assert rectified["record"]["output"] == f"rectified/{asset}.png"
    assert rectified["record"]["reprojection_error_px"] < 1e-6
    entry = next(item for item in rectified["outputs"] if item["id"] == asset)
    assert entry["rectified"] == f"rectified/{asset}.png"
    refused = rectify_asset(folder, {
        "asset": asset, "target_size": [90, 54],
        "corners": [[0, 0], [10, 0], [20, 0], [30, 0]]})
    assert refused["ok"] is False
    assert refused["record"]["status"] == "refused"
    with pytest.raises(ValueError, match="four corner"):
        rectify_asset(folder, {"asset": asset, "target_size": [90, 54], "corners": [[1, 1]]})


def test_grid_overlay_and_path_safety(tmp_path):
    state_dir, output_root = tmp_path / "state", tmp_path / "output"
    saved_state(tmp_path)
    run_job(MACHINE, "discover", 5, state_dir, output_root, lambda config: FakeClient())
    result = run_job(MACHINE, "download", 5, state_dir, output_root,
                     lambda config: FakeClient())
    folder = workspace_dir(output_root, MACHINE["id"])
    grid = grid_overlay(folder, result["outputs"][0]["processed"])
    assert grid[:2] == b"\xff\xd8"
    with pytest.raises(ValueError, match="escapes"):
        grid_overlay(folder, "../../secret.png")
    with pytest.raises(ValueError, match="relative"):
        grid_overlay(folder, str(folder / "processed" / "x.png"))
    with pytest.raises(FileNotFoundError):
        grid_overlay(folder, "processed/missing.png")


def test_page_is_self_contained():
    html = page_html()
    for needle in ('id="machine"', 'id="machine-filter"', 'id="machine-details"',
                   'id="suggestions"', 'id="machine-count"', 'id="workspace-summary"',
                   'id="urls"', 'id="hosts"', 'id="allow"', 'id="log"', 'id="gallery"',
                   'id="gallery-hint"', 'id="rect-asset"', 'id="rectify-hint"',
                   'id="clear-corners"', 'id="toasts"', '<canvas id="grid"',
                   "/api/machines", "/api/run", "/api/rectify", "Process &amp; analyze"):
        assert needle in html
    assert 'src="http' not in html
    assert 'href="http' not in html
    assert html.count("<script") == 1
    assert html.count("<style") == 1
    assert "prefers-color-scheme" in html
    assert "aria-live" in html


def test_list_outputs_on_missing_workspace(tmp_path):
    assert list_outputs(tmp_path / "nothing") == []


def url_json(url, payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"} if data else {}
    request = Request(url, data=data, headers=headers)
    try:
        with urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8"))


@pytest.fixture
def ui_server(tmp_path, loopback_sockets):
    server = create_server(state_dir=tmp_path / "state", output_root=tmp_path / "output",
                           port=0, client_factory=lambda config: FakeClient())
    thread = threading.Thread(target=server.serve_forever,
                              kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_server_binds_loopback_only(tmp_path):
    with pytest.raises(ValueError, match="loopback"):
        create_server(host="0.0.0.0", port=0, state_dir=tmp_path, output_root=tmp_path)


def test_ui_server_serves_page_and_machine_list(ui_server):
    with urlopen(ui_server + "/", timeout=10) as response:
        html = response.read().decode("utf-8")
    assert "<title>Pinball Asset Toolkit</title>" in html
    status, data = url_json(ui_server + "/api/machines")
    assert status == 200
    assert len(data["machines"]) == len(all_machines())
    assert len(data["machines"]) == len(snapshot_machines()) + len(
        load_stern_spike3()["machines"])
    by_id = {machine["id"]: machine for machine in data["machines"]}
    assert "godzilla" in by_id
    assert by_id["godzilla"]["platform"] == "SPIKE 2"
    assert by_id["godzilla"]["images"] == 0
    assert by_id["godzilla"]["rectified"] == 0
    assert by_id["ac-dc-remastered"]["platform"] == "SPIKE 3"
    assert by_id["ac-dc-remastered"]["platform_status"] == "confirmed"
    assert by_id["ac-dc-remastered"]["entries"] == 0
    assert by_id["ac-dc-remastered"]["images"] == 0
    assert by_id["fallout"]["platform_status"] == "unconfirmed"
    assert data["stern_spike3"]["confirmed"] == 4
    assert data["stern_spike3"]["unconfirmed"] == 2
    assert data["snapshot"]["counts"]["sets"] > 50
    status, payload = url_json(ui_server + "/api/machine?machine=godzilla")
    assert status == 200
    assert payload["config"] == {"search_urls": [], "approved_hosts": [],
                                 "allow_network": False, "year": None}
    assert payload["outputs"] == []
    status, payload = url_json(ui_server + "/api/machine?machine=nope")
    assert status == 400
    assert "Unknown machine" in payload["error"]


def test_ui_server_serves_stern_spike3_machines(ui_server):
    status, payload = url_json(ui_server + "/api/machine?machine=ac-dc-remastered")
    assert status == 200
    machine = payload["machine"]
    assert machine["title"] == "AC/DC Remastered"
    assert machine["manufacturer"] == "Stern"
    assert machine["platform"] == "SPIKE 3"
    assert machine["platform_status"] == "confirmed"
    assert machine["release_date"] == "2026-10-14"
    assert machine["entries"] == []
    assert machine["evidence"]
    assert "SPIKE 3" in machine["evidence"][0]["quote"]
    assert machine["suggested_sources"] == [
        "https://www.sternpinball.com/game/ac-dc-remastered/",
        "https://tiltamusements.com/ac-dc-remastered/",
    ]
    assert payload["workspace"] == "output/ac-dc-remastered"

    status, payload = url_json(ui_server + "/api/machine?machine=fallout")
    assert status == 200
    assert payload["machine"]["platform_status"] == "unconfirmed"
    assert payload["machine"]["evidence"] == []
    assert payload["machine"]["note"]
    assert payload["machine"]["suggested_sources"] == ["https://www.sternpinball.com/game/fallout/"]

    status, payload = url_json(ui_server + "/api/machine?machine=godzilla")
    assert status == 200
    assert payload["machine"]["suggested_sources"] == []

    status, saved = url_json(ui_server + "/api/machine", {
        "machine": "pokemon", "search_urls": "https://example.org/pokemon\n",
        "approved_hosts": "example.org\n", "allow_network": True})
    assert status == 200
    assert saved["config"]["search_urls"] == ["https://example.org/pokemon"]
    assert saved["machine"]["title"] == "Pokémon"
    assert saved["machine"]["suggested_sources"] == ["https://www.sternpinball.com/game/pokemon/"]
    assert saved["workspace"] == "output/pokemon"


def test_ui_server_save_run_errors_and_images(ui_server):
    status, payload = url_json(ui_server + "/api/machine", {
        "machine": "godzilla", "search_urls": "ftp://bad", "approved_hosts": "",
        "allow_network": True})
    assert status == 400
    assert "Expected an HTTP" in payload["error"]

    status, payload = url_json(ui_server + "/api/machine", {
        "machine": "godzilla", "search_urls": "https://example.org/gallery\n",
        "approved_hosts": "example.org\n", "allow_network": True})
    assert status == 200
    assert payload["config"]["search_urls"] == ["https://example.org/gallery"]

    status, discovered = url_json(ui_server + "/api/run", {
        "machine": "godzilla", "action": "discover", "limit": 5})
    assert status == 200
    assert discovered["ok"] is True
    status, downloaded = url_json(ui_server + "/api/run", {
        "machine": "godzilla", "action": "download", "limit": 5})
    assert status == 200
    assert downloaded["ok"] is True
    outputs = downloaded["outputs"]
    assert len(outputs) == 1
    status, machines = url_json(ui_server + "/api/machines")
    assert status == 200
    listed = {machine["id"]: machine for machine in machines["machines"]}
    assert listed["godzilla"]["images"] == 1

    with urlopen(ui_server + "/api/image?machine=godzilla&path="
                 + outputs[0]["processed"], timeout=10) as response:
        assert response.headers["Content-Type"] == "image/png"
        body = response.read()
    assert body[:8] == b"\x89PNG\r\n\x1a\n"

    with urlopen(ui_server + "/api/grid?machine=godzilla&path="
                 + outputs[0]["processed"], timeout=10) as response:
        assert response.headers["Content-Type"] == "image/jpeg"
        assert response.read()[:2] == b"\xff\xd8"

    status, payload = url_json(ui_server + "/api/run", {
        "machine": "godzilla", "action": "process", "limit": 1})
    assert status == 200
    assert payload["summary"]["processed"] == 1

    status, payload = url_json(
        ui_server + "/api/image?machine=godzilla&path=../../outside.png")
    assert status == 400

    status, payload = url_json(ui_server + "/api/rectify", {
        "machine": "godzilla", "asset": outputs[0]["id"], "target_size": [90, 54],
        "corners": [[5, 3], [95, 3], [95, 57], [5, 57]]})
    assert status == 200
    assert payload["ok"] is True
    assert payload["outputs"][0]["rectified"].startswith("rectified/")

    status, payload = url_json(ui_server + "/api/rectify", {
        "machine": "godzilla", "asset": outputs[0]["id"], "target_size": [90, 54],
        "corners": [[0, 0], [10, 0], [20, 0], [30, 0]]})
    assert status == 200
    assert payload["ok"] is False
    assert payload["record"]["status"] == "refused"

    status, payload = url_json(ui_server + "/api/unknown", {"machine": "godzilla"})
    assert status == 404


def test_machine_workspace_follows_alias_when_alias_has_assets(tmp_path):
    machine = {"id": "ac-dc-remastered", "workspace_aliases": ["stern-acdc-remastered"]}
    assert machine_workspace(tmp_path, machine) == tmp_path / "ac-dc-remastered"
    alias = tmp_path / "stern-acdc-remastered" / "metadata"
    alias.mkdir(parents=True)
    (alias / "assets.json").write_text("[]", encoding="utf-8")
    assert machine_workspace(tmp_path, machine) == tmp_path / "stern-acdc-remastered"
    primary = tmp_path / "ac-dc-remastered" / "metadata"
    primary.mkdir(parents=True)
    (primary / "assets.json").write_text("[]", encoding="utf-8")
    assert machine_workspace(tmp_path, machine) == tmp_path / "ac-dc-remastered"


def test_ui_server_uses_workspace_alias_for_acdc_remastered(tmp_path, loopback_sockets):
    output_root = tmp_path / "output"
    source = tmp_path / "samples"
    source.mkdir()
    Image.new("RGB", (40, 30), "blue").save(source / "a.png")
    assert ingest(output_root / "stern-acdc-remastered", source) == 1
    server = create_server(state_dir=tmp_path / "state", output_root=output_root, port=0,
                           client_factory=lambda config: FakeClient())
    thread = threading.Thread(target=server.serve_forever,
                              kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        status, payload = url_json(base + "/api/machine?machine=ac-dc-remastered")
        assert status == 200
        assert payload["workspace"] == "output/stern-acdc-remastered"
        assert len(payload["outputs"]) == 1
        status, data = url_json(base + "/api/machines")
        by_id = {machine["id"]: machine for machine in data["machines"]}
        assert by_id["ac-dc-remastered"]["images"] == 1
        assert by_id["ac-dc-remastered"]["rectified"] == 0
        assert by_id["godzilla"]["images"] == 0
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
