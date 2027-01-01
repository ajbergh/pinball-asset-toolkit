import io
from typing import ClassVar

from PIL import Image

from pinball_assets.acquisition import acquire_images, import_downloads, live_discover


class FakeClient:
    hosts: ClassVar[set[str]] = {"example.org"}

    def __init__(self):
        self.fetched = []

    def get(self, url):
        if url.endswith(".jpg"):
            stream = io.BytesIO()
            Image.new("RGB", (20, 30)).save(stream, format="JPEG")
            return stream.getvalue(), "image/jpeg"
        return b'<img src="/test.jpg">', "text/html"

    def fetch(self, url, path):
        self.fetched.append(url)
        body, mime = self.get(url)
        path.write_bytes(body)
        return {"bytes": len(body), "content_type": mime, "final_url": url, "resumed": False}


def test_live_to_ingest(tmp_path):
    config = {"machine": {"id": "demo"}, "discovery": {"seeds": [
        {"url": "https://example.org/gallery"},
    ]}}
    folder = tmp_path / "workspace"
    catalog, errors = live_discover(config, FakeClient(), folder)
    assert not errors
    records = acquire_images(folder, catalog, FakeClient())
    assert records[0]["status"] == "downloaded"
    assert import_downloads(folder) == 1
    assert import_downloads(folder) == 0


def test_cache_reuse(tmp_path):
    config = {"machine": {"id": "demo"}, "discovery": {"seeds": [
        {"url": "https://example.org/gallery"},
    ]}}
    folder = tmp_path / "workspace"
    catalog, _ = live_discover(config, FakeClient(), folder)
    first = acquire_images(folder, catalog, FakeClient())
    second = acquire_images(folder, catalog, FakeClient())
    assert second[0]["status"] == "cached"
    assert second[0]["sha256"] == first[0]["sha256"]
    assert import_downloads(folder) == 1


def test_unapproved_host_is_never_attempted(tmp_path):
    catalog = {"machine": {"id": "demo"}, "candidates": [
        {"url": "https://cdn.example.net/a.jpg", "kind": "image", "sources": []},
        {"url": "https://example.org/b.jpg", "kind": "image", "sources": []},
    ]}
    client = FakeClient()
    records = acquire_images(tmp_path / "workspace", catalog, client, limit=1)
    assert [record["url"] for record in records] == ["https://example.org/b.jpg"]
    assert client.fetched == ["https://example.org/b.jpg"]


def test_import_propagates_unambiguous_edition(tmp_path):
    config = {"machine": {"id": "demo", "editions": ["Premium"]},
              "discovery": {"seeds": [{
                  "url": "https://example.org/test.jpg", "kind": "image",
                  "edition": "Premium", "page_url": "https://example.org/game/",
              }]}}
    folder = tmp_path / "workspace"
    catalog, errors = live_discover(config, FakeClient(), folder)
    assert not errors
    acquire_images(folder, catalog, FakeClient())
    assert import_downloads(folder) == 1
    import json
    manifest = json.loads((folder / "metadata" / "assets.json").read_text(encoding="utf-8"))
    assert manifest[0]["edition"] == "Premium"


def test_import_leaves_conflicting_editions_unverified(tmp_path):
    folder = tmp_path / "workspace"
    catalog = {"machine": {"id": "demo", "editions": ["Premium", "Limited Edition"]},
               "candidates": [{
                   "url": "https://example.org/test.jpg", "kind": "image",
                   "permission": "unknown", "sources": [
                       {"page_url": "https://example.org/a", "edition": "Premium",
                        "evidence": "caption", "priority": 10, "observed_at": "fixed"},
                       {"page_url": "https://example.org/b", "edition": "Limited Edition",
                        "evidence": "caption", "priority": 10, "observed_at": "fixed"},
                   ],
               }]}
    acquire_images(folder, catalog, FakeClient())
    assert import_downloads(folder) == 1
    import json
    manifest = json.loads((folder / "metadata" / "assets.json").read_text(encoding="utf-8"))
    assert manifest[0]["edition"] == "unverified"
