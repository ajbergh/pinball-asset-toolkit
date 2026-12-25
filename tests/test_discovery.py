import pytest

from pinball_assets.discovery import discover, normalize_url


def test_discovery(tmp_path):
    config = {"machine": {"id": "demo", "editions": ["Premium"]}}
    html = tmp_path / "gallery.html"
    html.write_text(
        '<img src="/a.jpg" srcset="/a.jpg 400w, /b.jpg 1200w">'
        '<a href="/manual.pdf">manual</a><img src="data:image/png;base64,abc">',
        encoding="utf-8",
    )
    result = discover(config, html, "https://example.org/gallery", "Premium", "fixed")
    assert [x["url"] for x in result["candidates"]] == [
        "https://example.org/a.jpg", "https://example.org/b.jpg",
        "https://example.org/manual.pdf",
    ]
    assert len(result["candidates"][0]["sources"]) == 2
    assert result["candidates"][0]["permission"] == "unknown"
    assert result["candidates"][2]["kind"] == "document"


def test_invalid_edition():
    with pytest.raises(ValueError):
        discover({"machine": {"editions": ["Premium"]}}, edition="Legacy")


@pytest.mark.parametrize("url", ["file:///tmp/image.jpg", "https://user:pass@example.org/a"])
def test_invalid_url(url):
    with pytest.raises(ValueError):
        normalize_url(url)


def test_normalize_preserves_query():
    assert normalize_url("https://EXAMPLE.org/a?w=100#fragment") == (
        "https://example.org/a?w=100"
    )
