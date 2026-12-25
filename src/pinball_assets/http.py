"""Bounded, opt-in HTTP transport for explicitly approved public hosts."""

from __future__ import annotations

import ipaddress
import socket
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

from pinball_assets.discovery import normalize_url

AGENT = "PinballAssetToolkit/0.1"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PublicClient:
    def __init__(self, hosts, delay=1.0, timeout=15, max_bytes=25_000_000, retries=2):
        self.hosts = {host.lower() for host in hosts}
        self.delay = max(1.0, delay)
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.retries = max(0, min(5, retries))
        self.last = {}
        self.robots = {}
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def validate(self, url):
        url = normalize_url(url)
        parsed = urlsplit(url)
        host = parsed.hostname
        if parsed.scheme != "https" or host not in self.hosts or parsed.port not in (None, 443):
            raise ValueError("URL must use HTTPS and an approved host")
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        if not addresses or any(
            not ipaddress.ip_address(item[4][0]).is_global for item in addresses
        ):
            raise ValueError("Non-public destination")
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
        host = urlsplit(url).hostname
        if host not in self.robots:
            parser = RobotFileParser()
            try:
                body, _ = self._request(f"https://{host}/robots.txt", 512_000)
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
        visited = set()
        for _ in range(6):
            url = self.validate(url)
            if url in visited:
                raise ValueError("Redirect loop")
            visited.add(url)
            if not self.allowed(url):
                raise ValueError("Disallowed by robots policy")
            try:
                return self._request(url, self.max_bytes)
            except HTTPError as exc:
                if exc.code not in {301, 302, 303, 307, 308}:
                    raise
                location = exc.headers.get("Location")
                if not location:
                    raise
                # Restrict to same origin so relative HTML URLs retain their original host.
                destination = self.validate(urljoin(url, location))
                if urlsplit(destination).netloc != urlsplit(url).netloc:
                    raise ValueError("Cross-origin redirect refused") from exc
                # HTML discovery needs the final page URL; refuse path-changing redirects
                # until the transport returns final URL provenance.
                if urlsplit(destination).path != urlsplit(url).path:
                    raise ValueError("Path-changing redirect refused") from exc
                url = destination
        raise ValueError("Redirect limit exceeded")
