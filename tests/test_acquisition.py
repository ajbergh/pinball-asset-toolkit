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
