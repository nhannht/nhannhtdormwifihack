"""The HTTP side of talking to the router and the portal.

One instance is one browsing session: it keeps its own cookie jar and forgets
everything when it goes away. Each login attempt builds a fresh one, so a stale
cookie from a failed attempt can never leak into the next.

Standard library only, on purpose. The app ships as source that runs on the
system Python; the window needs Tkinter, which comes with it.
"""

from __future__ import annotations

import functools
import http.client
import ipaddress
import json
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from http.cookiejar import CookieJar
from typing import Any

from . import router_dns

# Sent on every request. The portal serves different content to clients it does
# not recognise as a desktop browser.
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
)


class ClientError(Exception):
    """A request that could not be made at all."""


@dataclass
class PortalResponse:
    """What came back from one request."""

    status_code: int
    final_url: str
    data: bytes

    @property
    def body(self) -> str:
        # `replace` rather than `strict`, because the router's own pages are not
        # always valid UTF-8 and a decoding error here would hide the page that
        # explains the problem.
        return self.data.decode("utf-8", "replace")

    @property
    def is_success(self) -> bool:
        return 200 <= self.status_code < 300

    def json(self) -> object:
        return json.loads(self.data.decode("utf-8", "replace"))


class _AcceptEveryStatus(urllib.request.HTTPDefaultErrorHandler):
    """Hand back 4xx and 5xx instead of raising.

    The login sequence reads status codes: a 502 from the portal is reported as
    "the portal answered VerifyUrl with HTTP 502", which is actionable, while a
    raised exception would arrive as a transport failure.

    This replaces the *default error handler*, not the error processor. The
    processor is what hands a 3xx to the redirect handler, so replacing that
    instead — which this did — silently stopped following redirects, and a
    hotspot that answers `/status` with `302 /login` then reads as "the router
    did not answer" forever. That is exactly what this hotspot does.
    """

    def http_error_default(self, req, fp, code, msg, hdrs) -> Any:
        # `Any` rather than the `HTTPError` typeshed declares, because that is
        # the one thing this override must not do: the real handler raises, and
        # the point of replacing it is to hand the response back so the caller
        # can read the status code and the body.
        return fp


class _GatewayTrust(urllib.request.HTTPSHandler):
    """Accept whatever certificate the gateway presents.

    A captive portal's router serves a self-signed certificate for an IP
    address, which no trust chain will ever validate. Refusing it would mean
    never being able to log in. This is limited to hosts on a private network,
    so a certificate problem out on the internet still fails the way it should.
    """

    def __init__(self, resolve=None) -> None:
        super().__init__()
        self._resolve = resolve
        # `HTTPSHandler` builds its own context in `__init__` and keeps it in a
        # private attribute, so take it once here rather than reaching for it on
        # every request. The fallback is the same default context it would have
        # built.
        self._secure: ssl.SSLContext = getattr(self, "_context", None) or ssl.create_default_context()

        insecure = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        insecure.check_hostname = False
        insecure.verify_mode = ssl.CERT_NONE
        self._insecure = insecure

    def https_open(self, req):
        connection = functools.partial(_ResolvedHTTPSConnection, resolve=self._resolve)
        host = urllib.parse.urlsplit(req.full_url).hostname or ""
        # `context` only. `check_hostname` was a parameter of HTTPSConnection up
        # to 3.13 and is gone in 3.14, where the handler bakes it into the
        # context instead — and the context already carries this handler's
        # choice either way.
        context = self._insecure if is_private_host(host) else self._secure
        return self.do_open(connection, req, context=context)


class _RouterResolved(urllib.request.HTTPHandler):
    """Plain HTTP, with the router asked where a name is before the system is.

    Every host in the sign-in sequence is on this network, so the router is the
    resolver that actually knows. See :mod:`dormwifi.router_dns` for why the
    system resolver cannot be trusted with that question.
    """

    def __init__(self, resolve=None) -> None:
        super().__init__()
        self._resolve = resolve

    def http_open(self, req):
        return self.do_open(
            functools.partial(_ResolvedHTTPConnection, resolve=self._resolve), req
        )


#: ``socket.create_connection``'s own "nothing was passed" marker, which has to
#: be handed through untouched: None means "wait forever", which is not the
#: same thing. Read with ``getattr`` because it is private.
_NO_TIMEOUT_GIVEN = getattr(socket, "_GLOBAL_DEFAULT_TIMEOUT", None)


class _RouterFirst:
    """``socket.create_connection``, with the router asked where a name is.

    This is handed to ``http.client`` as the connection's ``_create_connection``,
    so it sees the host the request was addressed to and nothing else changes:
    the ``Host`` header, the cookies and the certificate's name all stay the
    name, and only the address the socket goes to is different.

    The router's answer is abandoned if a connection to it fails, and the system
    resolver is then asked, so a router that answers nonsense costs one failed
    connect rather than the whole sign-in.
    """

    def __init__(self, resolve) -> None:
        self._resolve = resolve

    def __call__(self, address, timeout=_NO_TIMEOUT_GIVEN, source_address=None):
        host, port = address[0], address[1]
        found = None if _is_address(host) else self._resolve(host)
        if found:
            try:
                return socket.create_connection((found, port), timeout, source_address)
            except OSError:
                pass
        return socket.create_connection(address, timeout, source_address)


class _ResolvedHTTPConnection(http.client.HTTPConnection):
    """An HTTP connection that asks the router where a name is."""

    def __init__(self, host, port=None, resolve=None, **options) -> None:
        super().__init__(host, port, **options)
        if resolve is not None:
            self._create_connection = _RouterFirst(resolve)


class _ResolvedHTTPSConnection(http.client.HTTPSConnection):
    """The same for TLS, where the certificate's name must stay the name."""

    def __init__(self, host, port=None, resolve=None, **options) -> None:
        super().__init__(host, port, **options)
        if resolve is not None:
            self._create_connection = _RouterFirst(resolve)


def _is_address(host: str) -> bool:
    """Whether ``host`` is already an address, and needs no resolver at all."""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


class PortalClient:
    """One browsing session's worth of HTTP.

    ``gateway_ip`` is the router the sign-in is being done through. Given it,
    names are resolved by asking that router, which is what keeps the portal's
    name working while a VPN has taken over this machine's DNS.
    """

    def __init__(self, timeout: float = 20.0, gateway_ip: str = "") -> None:
        self._timeout = timeout
        self._cookies = CookieJar()
        resolve = router_dns.Resolver(gateway_ip) if gateway_ip else None
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self._cookies),
            _RouterResolved(resolve),
            _GatewayTrust(resolve),
            _AcceptEveryStatus,
        )
        self._headers = {
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9,vi;q=0.8",
        }

    # MARK: - Requests

    def get(
        self, url: str, headers: dict[str, str] | None = None, timeout: float | None = None
    ) -> PortalResponse:
        request = urllib.request.Request(url, method="GET")
        request.add_header("Accept", "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8")
        request.add_header("Upgrade-Insecure-Requests", "1")
        return self._send(request, headers, timeout)

    def post_json(
        self,
        url: str,
        body: object,
        referer: str | None,
        origin: str | None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> PortalResponse:
        payload = json.dumps(body, separators=(",", ":")).encode("utf-8")
        request = urllib.request.Request(url, data=payload, method="POST")
        request.add_header("Content-Type", "application/json; charset=UTF-8")
        request.add_header("Accept", "*/*")
        request.add_header("X-Requested-With", "XMLHttpRequest")
        if referer:
            request.add_header("Referer", referer)
        if origin:
            request.add_header("Origin", origin)
        return self._send(request, headers, timeout)

    def post_form(
        self,
        url: str,
        fields: list[tuple[str, str]],
        referer: str | None,
        origin: str | None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> PortalResponse:
        payload = form_encoded(fields).encode("utf-8")
        request = urllib.request.Request(url, data=payload, method="POST")
        request.add_header("Content-Type", "application/x-www-form-urlencoded")
        request.add_header("Upgrade-Insecure-Requests", "1")
        if referer:
            request.add_header("Referer", referer)
        if origin:
            request.add_header("Origin", origin)
        return self._send(request, headers, timeout)

    def _send(
        self,
        request: urllib.request.Request,
        headers: dict[str, str] | None,
        timeout: float | None,
    ) -> PortalResponse:
        for field, value in self._headers.items():
            request.add_header(field, value)
        for field, value in (headers or {}).items():
            request.add_header(field, value)

        try:
            with self._opener.open(request, timeout=timeout or self._timeout) as response:
                return PortalResponse(
                    status_code=response.status,
                    final_url=response.geturl(),
                    data=response.read(),
                )
        except urllib.error.HTTPError as error:
            # Only reachable for a status the redirect handler itself turned
            # into an error, such as a redirect loop.
            try:
                data = error.read() or b""
            finally:
                # The error object owns a response socket; leaving it open keeps
                # a connection and a file descriptor around until the GC.
                error.close()
            return PortalResponse(
                status_code=error.code,
                final_url=error.geturl() or request.full_url,
                data=data,
            )
        except ValueError as error:
            raise ClientError(f"Not a usable URL: {request.full_url}") from error


def form_encoded(fields: list[tuple[str, str]]) -> str:
    """Form bodies use `+` for a space, which plain quoting will not do."""

    def escape(text: str) -> str:
        return urllib.parse.quote(text, safe="-._* ").replace(" ", "+")

    return "&".join(f"{escape(name)}={escape(value)}" for name, value in fields)


def is_private_host(host: str) -> bool:
    """Private address ranges, plus loopback. Anything else is a public host.

    Every label has to be a plain decimal octet, and there have to be exactly
    four of them. An earlier version dropped the labels that were not numbers
    before counting, so ``10.0.0.1.evil.com`` counted as four octets, matched the
    10.x range, and had any certificate it presented accepted. The portal host is
    read from the router's login page, which an attacker on the captive network
    controls, so that name is reachable.
    """
    if host in ("localhost", "::1", "[::1]"):
        return True

    labels = host.split(".")
    if len(labels) != 4:
        return False

    octets: list[int] = []
    for label in labels:
        # Digits only, so "0x0a", "+1" and "١٠" are all rejected rather than
        # being coerced into an octet.
        if not label or len(label) > 3 or not all("0" <= character <= "9" for character in label):
            return False
        value = int(label)
        if value > 255:
            return False
        octets.append(value)

    first, second = octets[0], octets[1]
    if first == 10 or first == 127:
        return True
    if (first, second) == (192, 168):
        return True
    if first == 172 and 16 <= second <= 31:
        return True
    if (first, second) == (169, 254):
        return True
    return False
