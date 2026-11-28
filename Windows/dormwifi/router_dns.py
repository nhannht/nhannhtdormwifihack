"""Asking the router to resolve a name, instead of trusting this machine's.

A VPN that takes over DNS — Tailscale's MagicDNS is the one that broke this on
the dorm hotspot — points the system resolver at itself. While the hotspot is
signed out that resolver has nowhere to forward to, because the only way out is
the walled garden the sign-in is meant to open, so the portal's name stops
resolving and the sign-in dies at step 2 with "that name does not resolve",
eleven seconds at a time, while step 1 (which goes to the router by address)
keeps working. Turning the VPN off made the very next attempt succeed.

The router is the one device that knows where its own portal lives: while
captive it is the DNS server that hands out the portal's address, and while
signed in it is the forwarder the network gave this machine in the first place.
So ask it directly, with one A query over UDP and no dependencies, and let the
system resolver be the fallback rather than the authority.

Nothing here is allowed to raise: a router that ignores DNS must cost one
timeout and then get out of the way of the system resolver.
"""

from __future__ import annotations

import os
import socket
import struct

#: How long to wait for the router's answer, in seconds. A resolver on the same
#: link answers in single-digit milliseconds; anything slower than this is a
#: device that does not serve DNS and should not hold up a sign-in.
QUERY_TIMEOUT = 1.0

#: A record, class IN. The only question this module asks.
_TYPE_A = 1
_CLASS_IN = 1

#: DNS, the only port this module talks to. A constant so the tests can point a
#: loopback server at it without a DNS server on the machine.
PORT = 53

#: Enough for any answer to one A question, and small enough that a hostile
#: reply cannot make this allocate.
_MAX_REPLY = 2048


def resolve(name: str, server: str, timeout: float = QUERY_TIMEOUT) -> str | None:
    """The first IPv4 address ``server`` gives for ``name``, or None.

    None covers every way of not getting an answer: a name that does not exist,
    a server that is not listening, a reply that is not about this question.
    """
    return answered(name, server, timeout)[1]


def answered(name: str, server: str, timeout: float = QUERY_TIMEOUT) -> tuple[bool, str | None]:
    """Whether ``server`` answered at all, and the address it gave.

    The two are worth telling apart. A name the router says does not exist means
    the router is a resolver and this name is simply absent; silence means the
    router is not a resolver, and asking it again would cost another timeout for
    nothing.
    """
    if not name or not server:
        return (False, None)
    try:
        reply = ask(name, server, timeout)
    except (OSError, struct.error, ValueError):
        return (False, None)
    if reply is None:
        return (False, None)
    return (True, first_address(reply))


def ask(name: str, server: str, timeout: float = QUERY_TIMEOUT) -> bytes | None:
    """One UDP query to ``server``, and whatever it replied.

    The identifier is checked, so a stale or spoofed datagram for a different
    question is not read as the answer to this one.
    """
    identifier = int.from_bytes(os.urandom(2), "big")
    query = build_query(name, identifier)

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.sendto(query, (server, PORT))
        reply, _ = sock.recvfrom(_MAX_REPLY)

    if len(reply) < 12 or reply[:2] != query[:2]:
        return None
    return reply


def build_query(name: str, identifier: int) -> bytes:
    """A single recursion-desired A question, on the wire.

    A trailing dot is dropped, because ``v1.example.vn.`` and
    ``v1.example.vn`` are the same name and the settings file may carry either.
    """
    labels = name.rstrip(".").split(".")
    encoded = b""
    for label in labels:
        if not label:
            continue
        # `idna` for the internationalised case; it is a no-op for ASCII.
        payload = label.encode("idna")
        if len(payload) > 63:
            raise ValueError(f"{name} has a label longer than 63 bytes")
        encoded += bytes([len(payload)]) + payload
    encoded += b"\x00"

    header = struct.pack(">HHHHHH", identifier, 0x0100, 1, 0, 0, 0)
    question = encoded + struct.pack(">HH", _TYPE_A, _CLASS_IN)
    return header + question


def first_address(reply: bytes) -> str | None:
    """The first A record in a reply, following the answer section in order.

    A CNAME chain is walked by ignoring everything that is not an A record:
    the portal's name is answered directly on this hotspot, but a name that is
    one CNAME away must not be reported as unresolvable.
    """
    try:
        _, _, questions, answers, _, _ = struct.unpack(">HHHHHH", reply[:12])
        offset = 12
        for _ in range(questions):
            offset = skip_name(reply, offset) + 4
        for _ in range(answers):
            offset = skip_name(reply, offset)
            kind, klass, _ttl, length = struct.unpack(">HHIH", reply[offset : offset + 10])
            offset += 10
            if kind == _TYPE_A and klass == _CLASS_IN and length == 4:
                return socket.inet_ntoa(reply[offset : offset + 4])
            offset += length
    except (struct.error, IndexError, ValueError):
        return None
    return None


def skip_name(payload: bytes, offset: int) -> int:
    """The offset just past the name at ``offset``.

    A name is a run of length-prefixed labels ending in a zero byte, or a two
    byte pointer to somewhere earlier in the packet — which is how every real
    resolver writes the answer's name, because it is the question's name again.
    """
    while offset < len(payload):
        length = payload[offset]
        if length == 0:
            return offset + 1
        if length & 0xC0 == 0xC0:
            return offset + 2
        offset += 1 + length
    raise ValueError("a name runs past the end of the packet")


class Resolver:
    """One client's worth of router resolution: cached, and quietly retried.

    ``PortalClient`` builds one of these per session, so an answer lasts as long
    as the sign-in attempt it belongs to. A router that does not answer DNS at
    all is remembered, because paying a timeout for every name in the sequence
    would be worse than the problem this solves.
    """

    def __init__(self, server: str, timeout: float = QUERY_TIMEOUT) -> None:
        self._server = server
        self._timeout = timeout
        self._answers: dict[str, str | None] = {}
        self._worth_asking = bool(server)

    def __call__(self, name: str) -> str | None:
        key = name.lower().rstrip(".")
        if key in self._answers:
            return self._answers[key]
        if not self._worth_asking:
            return None

        reply, found = answered(key, self._server, self._timeout)
        if not reply:
            # Silence, not an absent name: this device does not serve DNS, and
            # paying a timeout for every name in the sign-in would be worse than
            # the problem this solves.
            self._worth_asking = False
            return None

        self._answers[key] = found
        return found
