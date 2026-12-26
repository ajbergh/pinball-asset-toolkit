"""Bounded, opt-in HTTP transport for explicitly approved public hosts."""

from __future__ import annotations

import ipaddress
import socket
import time
from http.client import HTTPConnection, HTTPSConnection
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

    def _request_once(self, url, limit):
        url = self.validate(url)
        host = urlsplit(url).hostname
        time.sleep(max(0, self.delay - (time.monotonic() - self.last.get(host, 0))))
        self.last[host] = time.monotonic()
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
            except HTTPError as exc:
                if exc.code not in {408, 429, 500, 502, 503, 504} or attempt == self.retries:
                    raise
                retry_after = exc.headers.get("Retry-After", "")
                if retry_after:
                    if not retry_after.isdecimal() or int(retry_after) > 60:
                        raise
                    time.sleep(max(2 ** attempt, int(retry_after)))
                else:
                    time.sleep(2 ** attempt)
            except (URLError, TimeoutError):
                if attempt == self.retries:
                    raise
                time.sleep(2 ** attempt)
        raise RuntimeError("Retry loop exhausted")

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

    def get(self, url):
        # Redirects are followed explicitly, never by urllib. Recheck policy at every hop.
        self.final_url = None
        visited = set()
        for _ in range(6):
            url = self.validate(url)
            if url in visited:
                raise ValueError("Redirect loop")
            visited.add(url)
            if not self.allowed(url):
                raise ValueError("Disallowed by robots policy")
            try:
                result = self._request(url, self.max_bytes)
                self.final_url = url
                return result
            except HTTPError as exc:
                if exc.code not in {301, 302, 303, 307, 308}:
                    raise
                location = exc.headers.get("Location")
                if not location:
                    raise
                # Each destination must be explicitly approved and pass robots checks.
                url = self.validate(urljoin(url, location))
        raise ValueError("Redirect limit exceeded")
