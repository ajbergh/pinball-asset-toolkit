"""Integration tests against a loopback fixture server; no external network."""

import hashlib
import io
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar
from urllib.parse import urlsplit

import pytest
from PIL import Image

from pinball_assets.acquisition import acquire_images, import_downloads, live_discover
from pinball_assets.discovery import normalize_url
from pinball_assets.http import IncompleteTransfer, PinnedHTTPConnection, PublicClient

ROBOTS = "User-agent: *\nCrawl-delay: 1\nDisallow: /private\n"


def _jpeg():
    stream = io.BytesIO()
    Image.new("RGB", (16, 24), "red").save(stream, format="JPEG")
    return stream.getvalue()


def _range_offset(header):
    if header.startswith("bytes=") and header.endswith("-"):
        digits = header[len("bytes="):-1]
        if digits.isdigit():
            return int(digits)
    return None


class FixtureHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    hits: ClassVar[list[str]] = []
    ranges: ClassVar[list[str]] = []
    flaky = 0

    def log_message(self, *args):
        return

    def _send(self, status, body=b"", content_type="text/html", headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _send_bounded(self, body, content_type="image/jpeg", ignore_range=False):
        offset = None if ignore_range else _range_offset(self.headers.get("Range", ""))
        if offset:
            if offset >= len(body):
                self._send(416, b"", "text/plain")
                return
            self._send(206, body[offset:], content_type, {
                "Content-Range": f"bytes {offset}-{len(body) - 1}/{len(body)}",
            })
            return
        self._send(200, body, content_type)

    def _send_truncated(self, body):
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body[: len(body) // 2])
        self.wfile.flush()
        self.close_connection = True

    def do_GET(self):
        type(self).hits.append(self.path)
        if "Range" in self.headers:
            type(self).ranges.append(self.headers["Range"])
        path = urlsplit(self.path).path
        if path == "/robots.txt":
            self._send(200, ROBOTS.encode(), "text/plain")
        elif path == "/old":
            self._send(302, b"", headers={"Location": "/gallery/new"})
        elif path == "/gallery/new":
            self._send(200, b'<img src="/images/a.jpg" srcset="/images/a.jpg 320w">')
        elif path == "/images/a.jpg":
            self._send_bounded(_jpeg())
        elif path == "/truncated":
            if _range_offset(self.headers.get("Range", "")) is None:
                self._send_truncated(_jpeg())
            else:
                self._send_bounded(_jpeg())
        elif path == "/norange":
            self._send_bounded(_jpeg() * 2, ignore_range=True)
        elif path == "/huge":
            self._send(200, b"x" * 8192, "text/plain")
        elif path == "/flaky":
            type(self).flaky += 1
            if type(self).flaky == 1:
                self._send(503, b"", "text/plain", {"Retry-After": "1"})
            else:
                self._send(200, b"recovered", "text/plain")
        else:
            self._send(404, b"missing", "text/plain")


@pytest.fixture
def server(loopback_sockets):
    FixtureHandler.hits = []
    FixtureHandler.ranges = []
    FixtureHandler.flaky = 0
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
    thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05},
                              daemon=True)
    thread.start()
    try:
        yield f"127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


@pytest.fixture
def client(server, monkeypatch):
    """Point the transport at the fixture server instead of public DNS/HTTPS."""

    def validate(url):
        return normalize_url(url)

    transport = PublicClient(["127.0.0.1"], timeout=5, max_bytes=4096, retries=2)
    transport.delay = 0
    transport.pinned["127.0.0.1"] = "127.0.0.1"
    monkeypatch.setattr(transport, "validate", validate)
    return transport


def test_fixture_redirect_and_final_url(server, client):
    body, mime = client.get(f"http://{server}/old")
    assert b"srcset" in body and mime == "text/html"
    assert client.final_url == f"http://{server}/gallery/new"
    assert "/old" in FixtureHandler.hits and "/gallery/new" in FixtureHandler.hits


def test_fixture_robots_disallow(server, client):
    with pytest.raises(ValueError, match="robots"):
        client.get(f"http://{server}/private/secret.jpg")
    assert "/private/secret.jpg" not in FixtureHandler.hits
    assert "/robots.txt" in FixtureHandler.hits
    assert client.delay >= 1  # Crawl-delay honoured from fixture robots.txt


def test_fixture_retry_after_recovery(server, client, monkeypatch):
    sleeps = []
    monkeypatch.setattr(time, "sleep", lambda seconds: sleeps.append(seconds))
    body, _ = client._request(f"http://{server}/flaky", 100)
    assert body == b"recovered"
    assert FixtureHandler.hits.count("/flaky") == 2
    assert sleeps


def test_fixture_size_limit(server, client):
    with pytest.raises(ValueError, match="size limit"):
        client._request(f"http://{server}/huge", 4096)


def test_fixture_live_discovery_and_acquisition(server, tmp_path, client):
    config = {"machine": {"id": "demo"}, "discovery": {"seeds": [
        {"url": f"http://{server}/gallery/new", "priority": 10},
    ]}}
    folder = tmp_path / "workspace"
    catalog, errors = live_discover(config, client, folder)
    assert not errors
    images = [c for c in catalog["candidates"] if c["kind"] == "image"]
    assert [c["url"] for c in images] == [f"http://{server}/images/a.jpg"]
    records = acquire_images(folder, catalog, client)
    assert records[0]["status"] == "downloaded"
    assert records[0]["final_url"] == f"http://{server}/images/a.jpg"
    stored = folder / "downloads" / records[0]["file"]
    assert hashlib.sha256(stored.read_bytes()).hexdigest() == records[0]["sha256"]
    assert records[0]["sha256"] == hashlib.sha256(_jpeg()).hexdigest()
    assert import_downloads(folder) == 1
    assets = json.loads((folder / "metadata" / "assets.json").read_text(encoding="utf-8"))
    assert assets[0]["source_urls"][0]["url"] == f"http://{server}/images/a.jpg"


def test_pinned_address_is_used_for_connections(monkeypatch):
    resolved = iter([
        [(2, 1, 6, "", ("93.184.216.34", 443))],
        [(2, 1, 6, "", ("93.184.216.99", 443))],
    ])
    transport = PublicClient(["example.org"], resolver=lambda *a, **k: next(resolved))
    transport.validate("https://example.org/a.jpg")
    assert transport.pinned["example.org"] == "93.184.216.34"
    # A later DNS answer must not redirect an already validated plan.
    transport.resolver("example.org", 443)
    calls = []
    monkeypatch.setattr("socket.create_connection", lambda address, *a, **k: calls.append(address))
    transport._connector("example.org")(("example.org", 443), 5)
    assert calls == [("93.184.216.34", 443)]


def test_unvalidated_host_cannot_connect():
    transport = PublicClient(["example.org"])
    with pytest.raises(OSError):
        transport._connector("example.org")(("example.org", 443), 5)


def test_pinned_connection_requires_validated_client():
    with pytest.raises(TypeError):
        PinnedHTTPConnection("example.org")


def test_fixture_resume_after_truncated_response(server, client, tmp_path, monkeypatch):
    sleeps = []
    monkeypatch.setattr(time, "sleep", lambda seconds: sleeps.append(seconds))
    target = tmp_path / "image.part"
    info = client.fetch(f"http://{server}/truncated", target)
    assert info["bytes"] == len(_jpeg())
    assert info["resumed"] is True
    assert info["final_url"] == f"http://{server}/truncated"
    assert target.read_bytes() == _jpeg()
    assert FixtureHandler.ranges == [f"bytes={len(_jpeg()) // 2}-"]
    assert sleeps  # one bounded retry after the incomplete transfer


def test_fixture_partial_file_retained_for_later_resume(server, client, tmp_path):
    client.retries = 0
    target = tmp_path / "image.part"
    with pytest.raises(IncompleteTransfer):
        client.fetch(f"http://{server}/truncated", target)
    partial = target.read_bytes()
    assert 0 < len(partial) < len(_jpeg())
    client.retries = 2
    info = client.fetch(f"http://{server}/truncated", target)
    assert info["resumed"] is True
    assert target.read_bytes() == _jpeg()


def test_fixture_resume_restarts_when_range_ignored(server, client, tmp_path):
    target = tmp_path / "image.part"
    target.write_bytes(b"stale bytes")
    info = client.fetch(f"http://{server}/norange", target)
    assert info["resumed"] is False
    assert info["bytes"] == len(_jpeg() * 2)
    assert target.read_bytes() == _jpeg() * 2


def test_fixture_fetch_discards_oversized_partial(server, client, tmp_path):
    target = tmp_path / "image.part"
    with pytest.raises(ValueError, match="size limit"):
        client.fetch(f"http://{server}/huge", target)
    assert not target.exists()


def test_fixture_acquisition_records_resumed_download(server, client, tmp_path, monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    url = f"http://{server}/truncated"
    catalog = {"machine": {"id": "demo"}, "candidates": [
        {"url": url, "kind": "image", "sources": [], "permission": "unknown"},
    ]}
    folder = tmp_path / "workspace"
    records = acquire_images(folder, catalog, client)
    assert records[0]["status"] == "downloaded"
    assert records[0]["resumed"] is True
    assert records[0]["sha256"] == hashlib.sha256(_jpeg()).hexdigest()
    assert not list((folder / "downloads").glob("*.part"))
