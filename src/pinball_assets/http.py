"""Bounded, opt-in HTTP transport for explicitly approved public hosts."""

from __future__ import annotations

import ipaddress
import socket
import time
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import (
    HTTPHandler,
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
)
from urllib.robotparser import RobotFileParser

from pinball_assets.discovery import normalize_url

AGENT = "PinballAssetToolkit/0.1"
RETRY_CODES = frozenset({408, 429, 500, 502, 503, 504})
REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
REDIRECT_LIMIT = 6
CHUNK = 65536


class IncompleteTransfer(OSError):
    """The response body ended before its declared length; the partial file is kept."""


# HTTPError is a URLError subclass; _retry_wait rejects non-retryable HTTP codes first.
TRANSIENT_ERRORS = (URLError, TimeoutError, ConnectionError, IncompleteTransfer,
                    HTTPException)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PinnedHTTPConnection(HTTPConnection):
    """Connect to the address validated for the host instead of re-resolving."""

    def __init__(self, host, *, client, **kwargs):
        super().__init__(host, **kwargs)
        self._create_connection = client._connector(self.host)


class PinnedHTTPSConnection(HTTPSConnection):
    """HTTPS variant; SNI and certificate checks still use the logical host."""

    def __init__(self, host, *, client, **kwargs):
        super().__init__(host, **kwargs)
        self._create_connection = client._connector(self.host)


class PinnedHTTPHandler(HTTPHandler):
    def __init__(self, client):
        super().__init__()
        self.client = client

    def http_open(self, req):
        return self.do_open(PinnedHTTPConnection, req, client=self.client)


class PinnedHTTPSHandler(HTTPSHandler):
    def __init__(self, client):
        super().__init__()
        self.client = client

    def https_open(self, req):
        return self.do_open(PinnedHTTPSConnection, req, client=self.client,
                            context=self._context)


class PublicClient:
    def __init__(self, hosts, delay=1.0, timeout=15, max_bytes=25_000_000, retries=2,
                 resolver=None):
        self.hosts = {host.lower() for host in hosts}
        self.delay = max(1.0, delay)
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.retries = max(0, min(5, retries))
        self.resolver = resolver or socket.getaddrinfo
        self.final_url = None
        self.last = {}
        self.robots = {}
        self.pinned = {}
        self.opener = build_opener(
            ProxyHandler({}), NoRedirect(),
            PinnedHTTPHandler(self), PinnedHTTPSHandler(self),
        )

    def _connector(self, host):
        """Return a socket factory bound to the address validated for ``host``."""

        def create(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
            ip = self.pinned.get((host or "").lower())
            if not ip:
                raise OSError("Host address was not validated before connecting")
            return socket.create_connection((ip, address[1]), timeout, source_address)

        return create

    def validate(self, url):
        url = normalize_url(url)
        parsed = urlsplit(url)
        host = parsed.hostname
        if parsed.scheme != "https" or host not in self.hosts or parsed.port not in (None, 443):
            raise ValueError("URL must use HTTPS and an approved host")
        addresses = self.resolver(host, 443, type=socket.SOCK_STREAM)
        if not addresses or any(
            not ipaddress.ip_address(item[4][0]).is_global for item in addresses
        ):
            raise ValueError("Non-public destination")
        # Pin the resolved address so a second lookup cannot change the destination.
        self.pinned[host] = addresses[0][4][0]
        return url

    def _throttle(self, host):
        time.sleep(max(0, self.delay - (time.monotonic() - self.last.get(host, 0))))
        self.last[host] = time.monotonic()

    def _retry_wait(self, exc, attempt):
        """Return seconds to wait before retrying, or None when a retry is not allowed."""
        if attempt >= self.retries:
            return None
        if isinstance(exc, HTTPError):
            if exc.code not in RETRY_CODES:
                return None
            retry_after = exc.headers.get("Retry-After", "")
            if not retry_after:
                return 2 ** attempt
            if not retry_after.isdecimal() or int(retry_after) > 60:
                return None
            return max(2 ** attempt, int(retry_after))
        if isinstance(exc, TRANSIENT_ERRORS):
            return 2 ** attempt
        return None

    def _request_once(self, url, limit):
        url = self.validate(url)
        host = urlsplit(url).hostname
        self._throttle(host)
        request = Request(url, headers={"User-Agent": AGENT, "Accept-Encoding": "identity"})
        with self.opener.open(request, timeout=self.timeout) as response:
            body = response.read(limit + 1)
            if len(body) > limit:
                raise ValueError("Response exceeds size limit")
            return body, response.headers.get_content_type()

    def _request(self, url, limit):
        for attempt in range(self.retries + 1):
            try:
                return self._request_once(url, limit)
            except TRANSIENT_ERRORS as exc:
                wait = self._retry_wait(exc, attempt)
                if wait is None:
                    raise
                time.sleep(wait)
        raise RuntimeError("Retry loop exhausted")

    def _download(self, url, path, offset, limit):
        """Append to ``path`` from ``offset`` when the server honours a byte range."""
        host = urlsplit(url).hostname
        self._throttle(host)
        headers = {"User-Agent": AGENT, "Accept-Encoding": "identity"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        request = Request(url, headers=headers)
        with self.opener.open(request, timeout=self.timeout) as response:
            start = 0
            if offset and response.status == 206:
                content_range = response.headers.get("Content-Range", "")
                if not content_range.startswith(f"bytes {offset}-"):
                    raise ValueError("Server returned an unexpected byte range")
                start = offset
            if start > limit:
                path.unlink(missing_ok=True)
                raise ValueError("Response exceeds size limit")
            declared = response.headers.get("Content-Length", "")
            expected = int(declared) if declared.isdecimal() else None
            content_type = response.headers.get_content_type()
            remaining = limit - start
            written = 0
            with path.open("ab" if start else "wb") as sink:
                while True:
                    block = response.read(min(CHUNK, remaining + 1))
                    if not block:
                        break
                    remaining -= len(block)
                    if remaining < 0:
                        sink.close()
                        path.unlink(missing_ok=True)
                        raise ValueError("Response exceeds size limit")
                    sink.write(block)
                    written += len(block)
        if expected is not None and written != expected:
            # Keep the partial file so the next attempt can resume from its length.
            raise IncompleteTransfer("Response ended before its declared length")
        return {"bytes": start + written, "content_type": content_type, "resumed": start > 0}
    def allowed(self, url):
        url = self.validate(url)
        parts = urlsplit(url)
        host = parts.hostname
        if host not in self.robots:
            parser = RobotFileParser()
            try:
                body, _ = self._request(f"{parts.scheme}://{parts.netloc}/robots.txt", 512_000)
                parser.parse(body.decode("utf-8", errors="replace").splitlines())
            except HTTPError as exc:
                if exc.code != 404:
                    raise
                parser.parse([])
            self.robots[host] = parser
        parser = self.robots[host]
        delay = parser.crawl_delay(AGENT)
        if delay:
            self.delay = max(self.delay, delay)
        return parser.can_fetch(AGENT, url)

    def _follow(self, url, fetch):
        """Validate each hop, apply robots rules, and follow redirects explicitly."""
        visited = set()
        for _ in range(REDIRECT_LIMIT):
            url = self.validate(url)
            if url in visited:
                raise ValueError("Redirect loop")
            visited.add(url)
            if not self.allowed(url):
                raise ValueError("Disallowed by robots policy")
            try:
                result = fetch(url)
                self.final_url = url
                return result
            except HTTPError as exc:
                if exc.code not in REDIRECT_CODES:
                    raise
                location = exc.headers.get("Location")
                if not location:
                    raise
                # Each destination must be explicitly approved and pass robots checks.
                url = self.validate(urljoin(url, location))
        raise ValueError("Redirect limit exceeded")

    def get(self, url):
        # Redirects are followed explicitly, never by urllib. Recheck policy at every hop.
        self.final_url = None
        return self._follow(url, lambda target: self._request(target, self.max_bytes))

    def fetch(self, url, path):
        """Download ``url`` into ``path``, resuming a kept partial file when supported."""
        self.final_url = None

        def transfer(target):
            offset = path.stat().st_size if path.exists() else 0
            info = self._download(target, path, offset, self.max_bytes)
            return {**info, "final_url": target, "resumed": offset > 0 and info["resumed"]}

        for attempt in range(self.retries + 1):
            try:
                return self._follow(url, transfer)
            except TRANSIENT_ERRORS as exc:
                wait = self._retry_wait(exc, attempt)
                if wait is None:
                    raise
                time.sleep(wait)
        raise RuntimeError("Retry loop exhausted")
