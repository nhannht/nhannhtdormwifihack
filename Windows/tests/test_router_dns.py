"""Asking the router where a name is, when the machine's own DNS cannot say.

These run against a UDP socket on the loopback, so no DNS server, no hotspot and
no network configuration is involved.
"""

from __future__ import annotations

import socket
import struct
import threading
import time
import unittest
from unittest import mock

from dormwifi import router_dns


def name_wire(name: str) -> bytes:
    """A domain name as the wire wants it: length-prefixed labels, then a zero."""
    out = b""
    for label in name.split("."):
        out += bytes([len(label)]) + label.encode("ascii")
    return out + b"\x00"


def canned(identifier: bytes = b"\x12\x34", answers: int = 2) -> bytes:
    """A reply to one A question, with the shape a real resolver sends.

    Two answers: a CNAME and then the address, both naming the question with a
    compression pointer, which is what every real reply does and what a parser
    that only understands plain labels would read as garbage.
    """
    header = identifier + struct.pack(">HHHHH", 0x8180, 1, answers, 0, 0)
    question = name_wire("portal.test") + struct.pack(">HH", 1, 1)
    if answers == 0:
        return header + question

    pointer = b"\xc0\x0c"
    target = name_wire("edge.test")
    cname = pointer + struct.pack(">HHIH", 5, 1, 60, len(target)) + target
    address = pointer + struct.pack(">HHIH", 1, 1, 60, 4) + bytes([10, 11, 0, 1])
    return header + question + cname + address


class FakeResolver:
    """A DNS server on the loopback that answers however it is told to.

    ``reply`` gets the query and returns the bytes to send back, or None to stay
    silent. Queries are counted, because whether the router was asked again is
    the whole difference between a resolver that works and one that costs a
    timeout per name.
    """

    def __init__(self, reply=None) -> None:
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._socket.bind(("127.0.0.1", 0))
        self._reply = reply
        self._stop = threading.Event()
        self.queries = 0
        self._thread = threading.Thread(target=self._serve, daemon=True)

    @property
    def port(self) -> int:
        return self._socket.getsockname()[1]

    def __enter__(self) -> FakeResolver:
        self._thread.start()
        return self

    def __exit__(self, *_exception) -> None:
        self._stop.set()
        self._socket.close()

    def _serve(self) -> None:
        self._socket.settimeout(0.1)
        while not self._stop.is_set():
            try:
                query, peer = self._socket.recvfrom(512)
            except (socket.timeout, OSError):
                continue
            self.queries += 1
            reply = self._reply(query) if self._reply else None
            if reply:
                try:
                    self._socket.sendto(reply, peer)
                except OSError:
                    pass


class QueryTests(unittest.TestCase):
    def test_the_question_is_one_recursive_a_query(self):
        query = router_dns.build_query("v1.awingconnect.vn", 0x1234)

        identifier, flags, questions, answers, authority, extra = struct.unpack(
            ">HHHHHH", query[:12]
        )
        self.assertEqual(identifier, 0x1234)
        self.assertEqual(flags, 0x0100)  # recursion desired, nothing else set
        self.assertEqual((questions, answers, authority, extra), (1, 0, 0, 0))
        self.assertEqual(
            query[12:], name_wire("v1.awingconnect.vn") + struct.pack(">HH", 1, 1)
        )

    def test_a_trailing_dot_names_the_same_host(self):
        self.assertEqual(
            router_dns.build_query("portal.test.", 1), router_dns.build_query("portal.test", 1)
        )

    def test_a_label_too_long_for_the_wire_is_refused(self):
        # DNS labels cap at 63 bytes, and a name that cannot be encoded should
        # fail here rather than as a mysterious timeout.
        with self.assertRaises(ValueError):
            router_dns.build_query("a" * 64 + ".test", 1)


class ReplyTests(unittest.TestCase):
    def test_the_address_is_read_through_a_compression_pointer(self):
        self.assertEqual(router_dns.first_address(canned()), "10.11.0.1")

    def test_a_reply_with_no_address_is_none(self):
        # NXDOMAIN, or a name that is only ever a CNAME: not an error here.
        self.assertIsNone(router_dns.first_address(canned(answers=0)))

    def test_rubbish_is_none_rather_than_an_exception(self):
        # This arrives over UDP from whatever answered, so it is not trusted to
        # be well formed.
        self.assertIsNone(router_dns.first_address(b"\x12\x34\x81\x80\x00\x01"))
        self.assertIsNone(router_dns.first_address(b"\x12\x34\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00\xc0"))
        self.assertIsNone(router_dns.first_address(b""))

    def test_a_name_ends_at_a_pointer_or_a_zero(self):
        payload = b"\x00" + name_wire("portal.test") + b"\x00\x01"
        self.assertEqual(router_dns.skip_name(payload, 0), 1)
        self.assertEqual(router_dns.skip_name(payload, 1), 1 + len(name_wire("portal.test")))
        self.assertEqual(router_dns.skip_name(b"\xc0\x0c", 0), 2)


class RoundTripTests(unittest.TestCase):
    def test_a_query_and_its_answer_over_a_real_socket(self):
        with FakeResolver(lambda query: canned(query[:2])) as server:
            with mock.patch.object(router_dns, "PORT", server.port):
                found = router_dns.resolve("portal.test", "127.0.0.1", timeout=2.0)

        self.assertEqual(found, "10.11.0.1")
        self.assertEqual(server.queries, 1)

    def test_an_answer_to_a_different_question_is_not_believed(self):
        # A stale datagram, or one an attacker on the network sent first: the
        # identifier is what tells them apart.
        with FakeResolver(lambda query: canned(b"\xff\xff")) as server:
            with mock.patch.object(router_dns, "PORT", server.port):
                found = router_dns.resolve("portal.test", "127.0.0.1", timeout=0.5)

        self.assertIsNone(found)

    def test_silence_is_none_rather_than_a_hang(self):
        with FakeResolver(None) as server:
            with mock.patch.object(router_dns, "PORT", server.port):
                started = time.monotonic()
                found = router_dns.resolve("portal.test", "127.0.0.1", timeout=0.2)
                took = time.monotonic() - started

        self.assertIsNone(found)
        self.assertLess(took, 2.0)


class ResolverTests(unittest.TestCase):
    def test_a_router_that_does_not_answer_is_asked_once(self):
        # The whole point is to stop a broken resolver from costing a timeout
        # per name in the sign-in sequence.
        with FakeResolver(None) as server:
            with mock.patch.object(router_dns, "PORT", server.port):
                resolver = router_dns.Resolver("127.0.0.1", timeout=0.2)
                self.assertIsNone(resolver("portal.test"))
                self.assertIsNone(resolver("another.test"))

        self.assertEqual(server.queries, 1)

    def test_a_name_that_does_not_exist_does_not_turn_the_router_off(self):
        # "No such name" is an answer from a resolver. Silence is not.
        with FakeResolver(lambda query: canned(query[:2], answers=0)) as server:
            with mock.patch.object(router_dns, "PORT", server.port):
                resolver = router_dns.Resolver("127.0.0.1", timeout=0.5)
                self.assertIsNone(resolver("absent.test"))
                self.assertIsNone(resolver("absent.test"))
                self.assertIsNone(resolver("other.test"))

        self.assertEqual(server.queries, 2)  # the repeat was cached, the new name was asked

    def test_an_answer_is_cached_for_the_session(self):
        with FakeResolver(lambda query: canned(query[:2])) as server:
            with mock.patch.object(router_dns, "PORT", server.port):
                resolver = router_dns.Resolver("127.0.0.1", timeout=2.0)
                self.assertEqual(resolver("portal.test"), "10.11.0.1")
                self.assertEqual(resolver("PORTAL.test."), "10.11.0.1")

        self.assertEqual(server.queries, 1)

    def test_no_gateway_means_no_question(self):
        resolver = router_dns.Resolver("")
        self.assertIsNone(resolver("portal.test"))


if __name__ == "__main__":
    unittest.main()
