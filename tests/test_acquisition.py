import io

from PIL import Image

from pinball_assets.acquisition import acquire_images, import_downloads, live_discover


class FakeClient:
    def get(self, url):
        if url.endswith(".jpg"):
            stream = io.BytesIO()
            Image.new("RGB", (20, 30)).save(stream, format="JPEG")
            return stream.getvalue(), "image/jpeg"
        return b'<img src="/test.jpg">', "text/html"

    def fetch(self, url, path):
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
