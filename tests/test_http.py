from email.message import Message
from urllib.error import HTTPError, URLError

import pytest

from pinball_assets.http import PublicClient


def test_retry_transient(monkeypatch):
    client = PublicClient(["example.org"], retries=2)
    calls = []

    def request(url, limit):
        calls.append(url)
        if len(calls) == 1:
            raise URLError("temporary")
        return b"ok", "text/plain"

    monkeypatch.setattr(client, "_request_once", request)
    monkeypatch.setattr("time.sleep", lambda _: None)
    assert client._request("https://example.org/a", 100) == (b"ok", "text/plain")
    assert len(calls) == 2


def test_no_retry_for_forbidden(monkeypatch):
    client = PublicClient(["example.org"])
    calls = []

    def request(url, limit):
        calls.append(url)
        raise HTTPError(url, 403, "Forbidden", Message(), None)

    monkeypatch.setattr(client, "_request_once", request)
    with pytest.raises(HTTPError):
        client._request("https://example.org/a", 100)
    assert len(calls) == 1


def test_robots_disallow(monkeypatch):
    client = PublicClient(["example.org"])
    monkeypatch.setattr(client, "validate", lambda url: url)
    monkeypatch.setattr(client, "_request", lambda url, limit: (
        b"User-agent: *\nDisallow: /private\n", "text/plain",
    ))
    with pytest.raises(ValueError, match="robots"):
        client.get("https://example.org/private/image.jpg")
    assert client.allowed("https://example.org/public/image.jpg")
