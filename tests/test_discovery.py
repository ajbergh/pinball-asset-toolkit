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


def test_catalog_accumulation(tmp_path):
    import json

    from pinball_assets.discovery import write_discovery

    config = {"machine": {"id": "demo"}}
    html = tmp_path / "gallery.html"
    html.write_text('<img src="/a.jpg">', encoding="utf-8")
    first = discover(config, html, "https://example.org/one", observed_at="one")
    path = write_discovery(tmp_path, first)
    html.write_text('<img src="/a.jpg"><img src="/b.jpg">', encoding="utf-8")
    second = discover(config, html, "https://example.org/two", observed_at="two")
    write_discovery(tmp_path, second)
    result = json.loads(path.read_text(encoding="utf-8"))
    assert len(result["candidates"]) == 2
    assert len(result["candidates"][0]["sources"]) == 2


def test_machine_identity():
    from pinball_assets.machine import validate_machine

    machine = {"id": "demo", "name": "Demo", "manufacturer": "Example", "year": 2026}
    validate_machine(machine)
    with pytest.raises(ValueError):
        validate_machine({**machine, "editions": ["Premium", "premium"]})


def test_structured_gallery_metadata(tmp_path):
    page = tmp_path / "gallery.html"
    page.write_text(
        '<img src="/thumb.jpg" data-full="/original.jpg">'
        '<script type="application/ld+json">'
        '{"image":[{"contentUrl":"/full.png"},"/other.jpg"]}'
        '</script>',
        encoding="utf-8",
    )
    config = {"machine": {"id": "demo"}, "discovery": {"seeds": [
        {"url": "https://example.org/gallery", "priority": 10},
    ]}}
    catalog = discover(config, page, "https://example.org/gallery")
    images = {c["url"]: c for c in catalog["candidates"] if c["kind"] == "image"}
    assert set(images) == {
        "https://example.org/thumb.jpg", "https://example.org/original.jpg",
        "https://example.org/full.png", "https://example.org/other.jpg",
    }
    assert images["https://example.org/full.png"]["sources"][0]["priority"] == 10
