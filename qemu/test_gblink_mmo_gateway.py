#!/usr/bin/env python3
"""End-to-end tests for the GB-Link MMO WebSocket presence gateway."""
import asyncio
import os
import sys
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import mmo_net as N
from gblink_mmo_proto import (
    MAX_REMOTE_PLAYERS,
    REMOTE_OBJECT_BASE,
    _iter_fields,
    decode_player_status,
    strip_remote_interaction,
)
from gblink_mmo_gateway import (
    GblinkMmoGateway,
    WebSocketPeer,
    accept_websocket,
    connect_websocket,
)
from mmo_ws_server import Gateway as MmoTestGateway


def varint(value):
    value = int(value) & 0xFFFFFFFFFFFFFFFF
    output = bytearray()
    while value > 0x7F:
        output.append((value & 0x7F) | 0x80)
        value >>= 7
    output.append(value)
    return bytes(output)


def field(number, value):
    return varint((number << 3) | 0) + varint(value)


def bytes_field(number, value):
    value = bytes(value)
    return varint((number << 3) | 2) + varint(len(value)) + value


def player_status(x, y, direction=1, interaction=None, extra=b""):
    payload = field(1, x) + field(2, y) + field(3, direction)
    if interaction is not None:
        payload += field(4, interaction)
    return payload + extra


def server_update(map_id, extra=b""):
    return field(6, map_id) + extra


def decode_fields(payload):
    return list(_iter_fields(payload))


class FakeGblinkServer:
    """Small text-login + binary-protobuf server implementing the GB-Link contract."""

    def __init__(self):
        self.server = None
        self.peer = None
        self.connected = asyncio.Event()
        self.incoming = asyncio.Queue()
        self.tasks = set()

    async def start(self):
        self.server = await asyncio.start_server(self._accept, "127.0.0.1", 0)
        return self.server.sockets[0].getsockname()[1]

    async def _accept(self, reader, writer):
        task = asyncio.create_task(self._session(reader, writer))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def _session(self, reader, writer):
        peer = None
        try:
            peer = await accept_websocket(reader, writer, path="/game")
            self.peer = peer
            self.connected.set()
            while True:
                message = await peer.read_message()
                if message is None:
                    break
                opcode, payload = message
                if opcode == 0x1 and payload.startswith(b"login~~"):
                    if payload.endswith(b"invalid-token"):
                        await peer.send_text("failed")
                    else:
                        await peer.send_text("success")
                elif opcode == 0x1 and payload.startswith(b"create~~"):
                    await peer.send_text("success~~test-account-token")
                elif opcode == 0x2:
                    await self.incoming.put(payload)
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            if peer is not None:
                await peer.close()
            self.peer = None

    async def close(self):
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()
        for task in list(self.tasks):
            task.cancel()
        if self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)


class GblinkMmoGatewayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fake_game = FakeGblinkServer()
        self.game_port = await self.fake_game.start()

        self.mmo = MmoTestGateway("127.0.0.1", 0, "/mmo", maxp=16)
        self.stop_mmo = threading.Event()

        def poll_mmo():
            while not self.stop_mmo.is_set():
                self.mmo.poll(0.02)
        self.mmo_thread = threading.Thread(target=poll_mmo, daemon=True)
        self.mmo_thread.start()

        self.gateway = GblinkMmoGateway(
            "127.0.0.1", 0, "/gblink",
            "ws://127.0.0.1:%d/game" % self.game_port,
            "ws://127.0.0.1:%d/mmo" % self.mmo.address[1],
        )
        address = await self.gateway.start()
        self.client = await connect_websocket(
            "ws://127.0.0.1:%d/gblink" % address[1]
        )

    async def asyncTearDown(self):
        if self.client is not None:
            await self.client.close()
        await self.gateway.close()
        await self.fake_game.close()
        self.stop_mmo.set()
        self.mmo_thread.join(timeout=2)
        self.mmo.close()

    async def receive(self, peer, expected_opcode=None, timeout=2):
        message = await asyncio.wait_for(peer.read_message(), timeout=timeout)
        self.assertIsNotNone(message)
        if expected_opcode is not None:
            self.assertEqual(message[0], expected_opcode)
        return message[1]

    async def login(self):
        await self.client.send_text("login~~opaque-account-token")
        reply = await self.receive(self.client, 0x1)
        self.assertEqual(reply, b"success")
        for _ in range(100):
            if self.mmo.boards and self.mmo.boards[0].welcomed:
                break
            await asyncio.sleep(0.01)
        self.assertTrue(self.mmo.boards and self.mmo.boards[0].welcomed)
        # Establish the game's authoritative current map before PlayerStatus.
        initial = server_update(3)
        await self.fake_game.peer.send_binary(initial)
        self.assertEqual(await self.receive(self.client, 0x2), initial)

    async def test_login_is_proxied_and_remote_presence_is_added_separately(self):
        await self.login()
        local = player_status(240, 256, 1)
        await self.client.send_binary(local)
        proxied = await asyncio.wait_for(self.fake_game.incoming.get(), 2)
        self.assertEqual(proxied, local)
        for _ in range(100):
            if self.mmo.boards[0].state is not None:
                break
            await asyncio.sleep(0.01)
        self.assertIsNotNone(self.mmo.boards[0].state)
        self.assertEqual(
            (self.mmo.boards[0].state.group, self.mmo.boards[0].state.num,
             self.mmo.boards[0].state.x, self.mmo.boards[0].state.y),
            (0xFE, 3, 15, 16)
        )

        # A second authenticated adapter joins the same MMO map.
        other = await connect_websocket(
            "ws://127.0.0.1:%d/mmo" % self.mmo.address[1]
        )
        try:
            await other.send_binary(N.encode(N.HELLO, version=1))
            welcome = N.Reader().feed(await self.receive(other, 0x2))
            self.assertEqual(welcome[0][0], N.WELCOME)
            await other.send_binary(N.encode(
                N.STATE, state=N.State(0xFE, 3, 16, 18, 1, 0, 0)
            ))
            await asyncio.sleep(0.1)

            # The original GB-Link game update is preserved byte-for-byte.
            original = server_update(3, field(11, 12345))
            await self.fake_game.peer.send_binary(original)
            received_original = await self.receive(self.client, 0x2)
            self.assertEqual(received_original, original)

            # The remote MMO player arrives as a separate additive update.
            addition = await self.receive(self.client, 0x2)
            fields = decode_fields(addition)
            objects = [value for n, wire, value in fields if n == 1 and wire == 2]
            self.assertEqual(len(objects), 1)
            obj = {n: value for n, wire, value in _iter_fields(objects[0]) if wire == 0}
            self.assertEqual(obj[1], REMOTE_OBJECT_BASE | 1)
            self.assertEqual((obj[2], obj[3]), (256, 288))
            self.assertLessEqual(len(addition), 508)
        finally:
            await other.close()

    async def test_interaction_only_payload_is_dropped_instead_of_resetting_player_position(self):
        await self.login()
        await self.client.send_binary(field(4, REMOTE_OBJECT_BASE | 9))
        valid = player_status(240, 256, 1)
        await self.client.send_binary(valid)
        proxied = await asyncio.wait_for(self.fake_game.incoming.get(), 2)
        self.assertEqual(proxied, valid)

    async def test_remote_avatar_interaction_id_is_removed_but_game_fields_survive(self):
        await self.login()
        interaction = REMOTE_OBJECT_BASE | 5
        raw = player_status(240, 256, 1, interaction, field(5, 2) + field(6, 4))
        await self.client.send_binary(raw)
        proxied = await asyncio.wait_for(self.fake_game.incoming.get(), 2)
        self.assertNotIn(4, [n for n, _wire, _value in decode_fields(proxied)])
        self.assertIn(5, [n for n, _wire, _value in decode_fields(proxied)])
        self.assertIn(6, [n for n, _wire, _value in decode_fields(proxied)])
        self.assertEqual(decode_player_status(proxied).x, 240)

    async def test_browser_message_limit_matches_gblink_upstream(self):
        await self.client.send_binary(b"x" * 1025)
        closed = await asyncio.wait_for(self.client.read_message(), 2)
        self.assertIsNone(closed)
        self.assertTrue(self.fake_game.incoming.empty())

    async def test_login_failure_does_not_connect_to_presence(self):
        await self.client.send_text("login~~invalid-token")
        reply = await self.receive(self.client, 0x1)
        self.assertEqual(reply, b"failed")
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.mmo.boards), 0)

    async def test_account_creation_is_proxied_without_presence(self):
        await self.client.send_text("create~~new-player~~mail@example.test")
        reply = await self.receive(self.client, 0x1)
        self.assertEqual(reply, b"success~~test-account-token")
        self.assertEqual(len(self.mmo.boards), 0)


class GblinkMmoGatewaySafetyTests(unittest.TestCase):
    def test_remote_interaction_filter_preserves_other_protobuf_fields(self):
        payload = player_status(
            16, 32, 4, REMOTE_OBJECT_BASE | 7, field(5, 1) + field(6, 3)
        )
        filtered = strip_remote_interaction(payload)
        numbers = [number for number, _wire, _value in decode_fields(filtered)]
        self.assertNotIn(4, numbers)
        self.assertEqual(numbers, [1, 2, 3, 5, 6])

    def test_interaction_filter_preserves_untouched_raw_fields(self):
        # Field 1 uses a valid but non-minimal varint representation.
        prefix = bytes((0x08, 0x90, 0x00)) + field(2, 32)
        payload = prefix + field(4, REMOTE_OBJECT_BASE | 3) + bytes((0, 0, 0))
        self.assertEqual(strip_remote_interaction(payload), prefix + bytes((0, 0, 0)))


    def test_protobuf_unknown_direction_defaults_right(self):
        decoded = decode_player_status(field(1, 16) + field(2, 32))
        self.assertEqual(decoded.direction, 0)

    def test_bridge_word_padding_is_accepted_without_changing_position(self):
        decoded = decode_player_status(player_status(80, 96, 1) + b"\0\0\0")
        self.assertEqual((decoded.x, decoded.y), (80, 96))


if __name__ == "__main__":
    unittest.main(verbosity=2)
