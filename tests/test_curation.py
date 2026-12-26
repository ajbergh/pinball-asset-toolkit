import json

import pytest

from pinball_assets.curation import acquisition_summary, curate
from pinball_assets.discovery import write_discovery
from pinball_assets.http import PublicClient


def test_curation(tmp_path):
    url = "https://example.org/a.jpg"
    catalog = {"machine": {"id": "demo"}, "schema_version": 1,
               "candidates": [{"url": url, "kind": "image", "sources": []}]}
    curate(catalog, exclude=[url])
    write_discovery(tmp_path, catalog)
    assert acquisition_summary(tmp_path)["eligible_images"] == 0
    curate(catalog, include=[url])
    write_discovery(tmp_path, catalog, replace=True)
    assert acquisition_summary(tmp_path)["statuses"] == {"pending": 1}
    with pytest.raises(ValueError):
        curate(catalog, include=["https://example.org/unknown"])


@pytest.mark.parametrize("url", [
    "http://example.org/a", "https://other.example/a", "https://example.org:8443/a",
])
def test_reject_unapproved_destination(url):
    with pytest.raises(ValueError):
        PublicClient(["example.org"]).validate(url)


def test_reject_private_dns(monkeypatch):
    monkeypatch.setattr("socket.getaddrinfo", lambda *a, **kw: [
        (2, 1, 6, "", ("127.0.0.1", 443)),
    ])
    with pytest.raises(ValueError):
        PublicClient(["example.org"]).validate("https://example.org/a")


def test_summary_reports_unapproved_hosts(tmp_path):
    catalog = {"machine": {"id": "demo"}, "schema_version": 1, "candidates": [
        {"url": "https://cdn.example.net/a.jpg", "kind": "image", "sources": []},
        {"url": "https://example.org/b.jpg", "kind": "image", "sources": []},
    ]}
    write_discovery(tmp_path, catalog)
    summary = acquisition_summary(tmp_path, hosts=["example.org"])
    assert summary["unapproved_images"] == 1
    assert summary["unapproved_hosts"] == ["cdn.example.net"]
    assert summary["statuses"] == {"pending": 2}
    assert summary["coverage"]["candidates"] == 2
    assert summary["coverage"]["by_kind"] == {"image": 2}
    assert summary["coverage"]["hosts"] == 2
    assert summary["coverage"]["without_sources"] == 2


def test_summary_separates_failures_of_excluded_candidates(tmp_path):
    url = "https://example.org/a.jpg"
    catalog = {"machine": {"id": "demo"}, "schema_version": 1,
               "candidates": [{"url": url, "kind": "image", "sources": []}]}
    curate(catalog, exclude=[url])
    write_discovery(tmp_path, catalog, replace=True)
    (tmp_path / "metadata" / "acquisition.json").write_text(
        json.dumps([{"url": url, "status": "failed", "error": "boom"}]),
        encoding="utf-8",
    )
    summary = acquisition_summary(tmp_path, hosts=["example.org"])
    assert summary["failures"] == []
    assert summary["inactive_failures"] == 1
    assert summary["eligible_images"] == 0
