"""SSRF-safe outbound HTTP: fetch a URL a caller or a config named without reaching this PC's network.

A URL that comes from a request, a stored setting or a webhook payload can name an internal address:
the PC itself, the LAN, a cloud metadata service, or a public name that resolves to one of those. A
plain HTTP client fetches it, and follows a redirect to it, so the app becomes a proxy into the
network behind it. This module is the one door for such a fetch:

- the scheme is `http` or `https`, with no user info in the URL;
- the host is resolved here, and every address it resolves to must be public: private, loopback,
  link-local, shared, reserved, multicast, unspecified and cloud-metadata addresses are refused,
  IPv4 mapped into IPv6 included;
- the connection goes to the address that was checked, never a second lookup, so a name that
  re-resolves to an internal address between check and connect (DNS rebinding) cannot win; TLS
  still verifies the certificate against the host name;
- every redirect hop is re-checked the same way, redirects are capped, and credentials are dropped
  when a redirect leaves the origin;
- the response body is read up to a cap.

Loopback is allowed only when a call passes `allow_loopback=True`, for one sibling service on this
PC; it never opens the LAN. Proxies from the environment are not used, since a proxy would make the
connect step bypass the address check.

Every refusal raises `OutboundRefused` with its own `reason`, so a log tells a private target from a
redirect loop. Reference: docs/security-ratchet.md ("Safe remote control").

Vendor-verbatim: adopters copy this file byte-identical into their own `src/` (manifest key
`safe_outbound`). Stdlib only, Python 3.9+.
"""

from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Union
from urllib.parse import urljoin, urlsplit

# Written with Union: a module-level alias is evaluated at import, and 3.9 has no `X | Y` there.
IPAddress = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]  # noqa: UP007
#: Resolves (host, port) to the addresses a connection could reach; `socket.getaddrinfo` by default.
Resolver = Callable[[str, int], Sequence[str]]

DEFAULT_TIMEOUT_S = 10.0
DEFAULT_MAX_REDIRECTS = 3
DEFAULT_MAX_BODY = 5 * 1024 * 1024
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_DEFAULT_PORTS = {"http": 80, "https": 443}
# Cloud instance-metadata endpoints. They are already non-public addresses; naming them gives the
# refusal its own reason, because reaching one hands out the machine's cloud credentials.
METADATA_ADDRESSES = frozenset(ipaddress.ip_address(a) for a in (
    # port-host-exempt: addresses this module refuses, never a host the app reaches
    "169.254.169.254", "169.254.170.2", "100.100.100.200", "fd00:ec2::254",
))
# Headers that carry the caller's identity; a redirect to another origin must not receive them.
_CREDENTIAL_HEADERS = frozenset({"authorization", "cookie", "proxy-authorization"})


class OutboundRefused(Exception):
    """The fetch was refused before or during the request; `reason` names the condition."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class Response:
    """The final response after redirects: status, headers (lower-cased names), body and the URL served."""

    status: int
    headers: dict[str, str]
    body: bytes
    url: str
    redirects: list[str] = field(default_factory=list)


def _system_resolver(host: str, port: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise OutboundRefused("resolve_failed", f"{host}: {exc}") from exc
    return [str(info[4][0]) for info in infos]


def _unwrap(ip: IPAddress) -> IPAddress:
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return ip.ipv4_mapped
        if ip.sixtofour is not None:
            return ip.sixtofour
        if ip.teredo is not None:
            return ip.teredo[1]
    return ip


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return False
    return True


def address_refusal(address: str, *, allow_loopback: bool = False) -> str | None:
    """The reason `address` may not be reached, or None when it may."""
    try:
        ip = _unwrap(ipaddress.ip_address(address.split("%", 1)[0]))
    except ValueError:
        return "bad_address"
    if ip in METADATA_ADDRESSES:
        return "metadata_address"
    if ip.is_loopback:
        return None if allow_loopback else "loopback_address"
    if ip.is_multicast or ip.is_unspecified or not ip.is_global:
        return "private_address"
    return None


@dataclass(frozen=True)
class Target:
    """A checked URL: where to connect (the pinned address) and what to call the host."""

    scheme: str
    host: str
    port: int
    path: str
    address: str


def check_url(url: str, *, allow_loopback: bool = False, resolver: Resolver | None = None) -> Target:
    """Resolve and check `url`; raise `OutboundRefused` unless every address it reaches is allowed."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS:
        raise OutboundRefused("bad_scheme", repr(parts.scheme))
    if parts.username is not None or parts.password is not None:
        raise OutboundRefused("credentials_in_url", "send credentials in a header, never in the URL")
    host = parts.hostname
    if not host:
        raise OutboundRefused("no_host", url)
    try:
        port = parts.port or _DEFAULT_PORTS[scheme]
    except ValueError as exc:
        raise OutboundRefused("bad_port", str(exc)) from exc
    addresses = [host] if _is_ip_literal(host) else list((resolver or _system_resolver)(host, port))
    if not addresses:
        raise OutboundRefused("resolve_failed", f"{host}: no address")
    # Every address must pass: a name with one public and one internal record would otherwise let the
    # connect step pick the internal one.
    for address in addresses:
        reason = address_refusal(address, allow_loopback=allow_loopback)
        if reason:
            raise OutboundRefused(reason, f"{host} resolves to a non-public address")
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    return Target(scheme, host, port, path, addresses[0])


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """Connects to the checked address while the request still names the host."""

    def __init__(self, target: Target, timeout: float) -> None:
        super().__init__(target.host, target.port, timeout=timeout)
        self._address = target.address

    def connect(self) -> None:
        self.sock = socket.create_connection((self._address, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """The TLS face of `_PinnedHTTPConnection`: the certificate is verified against the host name."""

    def __init__(self, target: Target, timeout: float, context: ssl.SSLContext) -> None:
        super().__init__(target.host, target.port, timeout=timeout, context=context)
        self._address = target.address
        self._tls = context

    def connect(self) -> None:
        raw = socket.create_connection((self._address, self.port), self.timeout)
        self.sock = self._tls.wrap_socket(raw, server_hostname=self.host)


def _origin(target: Target) -> tuple[str, str, int]:
    return (target.scheme, target.host.lower(), target.port)


def fetch(
    url: str,
    *,
    method: str = "GET",
    headers: Mapping[str, str] | None = None,
    body: bytes | None = None,
    timeout: float = DEFAULT_TIMEOUT_S,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    max_body: int = DEFAULT_MAX_BODY,
    allow_loopback: bool = False,
    resolver: Resolver | None = None,
    tls_context: ssl.SSLContext | None = None,
) -> Response:
    """Fetch `url`, re-checking every redirect hop; raise `OutboundRefused` on any refused step.

    `allow_loopback=True` lets this one call reach this PC (a sibling service); nothing allows the LAN.
    A 303, or a 301/302 answering a POST, continues as a body-less GET, as browsers do.
    """
    context = tls_context or ssl.create_default_context()
    sent = dict(headers or {})
    hops: list[str] = []
    current = url
    origin: tuple[str, str, int] | None = None
    while True:
        target = check_url(current, allow_loopback=allow_loopback, resolver=resolver)
        if origin is not None and _origin(target) != origin:
            sent = {k: v for k, v in sent.items() if k.lower() not in _CREDENTIAL_HEADERS}
        origin = _origin(target)
        conn: http.client.HTTPConnection
        if target.scheme == "https":
            conn = _PinnedHTTPSConnection(target, timeout, context)
        else:
            conn = _PinnedHTTPConnection(target, timeout)
        try:
            conn.request(method, target.path, body=body, headers=sent)
            resp = conn.getresponse()
            location = resp.getheader("Location")
            if resp.status in _REDIRECTS and location:
                resp.read(max_body)
                if len(hops) >= max_redirects:
                    raise OutboundRefused("too_many_redirects", f"more than {max_redirects}")
                hops.append(current)
                current = urljoin(current, location)
                if resp.status == 303 or (resp.status in (301, 302) and method.upper() == "POST"):
                    method, body = "GET", None
                    sent = {k: v for k, v in sent.items() if k.lower() not in ("content-type", "content-length")}
                continue
            data = resp.read(max_body + 1)
            if len(data) > max_body:
                raise OutboundRefused("body_too_large", f"more than {max_body} bytes")
            return Response(resp.status, {k.lower(): v for k, v in resp.getheaders()}, data, current, hops)
        finally:
            conn.close()
