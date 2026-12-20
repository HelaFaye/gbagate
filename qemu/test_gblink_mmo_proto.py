#!/usr/bin/env python3
"""Protocol compatibility tests against GB-Link/gba-mmo's checked-in .proto schema."""
import sys
import unittest

HERE = __import__("os").path.dirname(__import__("os").path.abspath(__file__))
sys.path.insert(0, HERE)

import mmo_net as N
from gblink_mmo_proto import (
    DEFAULT_MAP_BINDINGS,
    GbaMmoAdapter,
    MAX_REMOTE_PLAYERS,
    MAX_SERVER_UPDATE_BYTES,
    ProtobufError,
    REMOTE_OBJECT_BASE,
    _iter_fields,
    decode_player_status,
)


def varint(value):
    value = int(value) & 0xFFFFFFFFFFFFFFFF
    out = bytearray()
    while value > 0x7F:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def field(number, value):
    return varint((number << 3) | 0) + varint(value)


def bytes_field(number, value):
    return varint((number << 3) | 2) + varint(len(value)) + value


def player_status(x, y, direction=1, extra=b""):
    return field(1, x) + field(2, y) + field(3, direction) + extra


def server_update(map_id):
    return field(6, map_id)


def nested_fields(payload, wanted):
    return [value for number, wire, value in _iter_fields(payload)
            if number == wanted and wire == 2]


class GbaMmoProtoTests(unittest.TestCase):
    def test_player_status_decode_matches_upstream_field_numbers(self):
        status = decode_player_status(player_status(240, 128, 1, field(4, 99)))
        self.assertEqual((status.x, status.y, status.direction), (240, 128, 1))

    def test_player_status_signed_int32_and_unknown_fields(self):
        status = decode_player_status(player_status(-8, 256, 3, field(31, 1234)))
        self.assertEqual((status.x, status.y, status.direction), (-8, 256, 3))

    def test_unspecified_direction_uses_upstream_default_sprite_direction(self):
        status = decode_player_status(field(1, 8) + field(2, 16))
        self.assertEqual(status.direction, 0)

    def test_unknown_direction_falls_back_right_and_place_uses_right_enum(self):
        adapter = GbaMmoAdapter()
        adapter.handle_server_update(server_update(3))
        frame = adapter.handle_player_status(field(1, 8) + field(2, 16))
        local = N.Reader().feed(frame)[0][1]["state"]
        self.assertEqual(local.facing, 4)

        adapter.handle_mmo_bytes(N.encode(
            N.PLACE, state=N.State(0xFE, 3, 7, 9, 4, 0, 0)
        ))
        _state, additions = adapter.handle_server_update(server_update(3))
        correction = decode_player_status(nested_fields(additions[-1], 4)[0])
        self.assertEqual(correction.direction, 4)

    def test_unknown_map_removes_previously_visible_remote_players(self):
        adapter = GbaMmoAdapter()
        adapter.handle_mmo_bytes(N.encode(N.WELCOME, pid=4, maxp=16))
        adapter.handle_server_update(server_update(3))
        adapter.handle_player_status(player_status(80, 96, 1))
        remote = N.State(0xFE, 3, 5, 6, 1, 0, 0)
        adapter.handle_mmo_bytes(N.encode(N.PLAYER, pid=2, state=remote))
        adapter.handle_server_update(server_update(3))
        state_frame, additions = adapter.handle_server_update(server_update(99))
        removed = [v for n, w, v in _iter_fields(additions[0]) if n == 10 and w == 0]
        self.assertEqual(removed, [REMOTE_OBJECT_BASE | 2])
        self.assertIsNotNone(state_frame)
        off_map = N.Reader().feed(state_frame)[0][1]["state"]
        self.assertEqual((off_map.group, off_map.num), (0xFF, 4))

    def test_player_status_rejects_malformed_or_missing_coordinates(self):
        with self.assertRaises(ProtobufError):
            decode_player_status(field(1, 20))
        with self.assertRaises(ProtobufError):
            decode_player_status(player_status(20, 20, 5))
        with self.assertRaises(ProtobufError):
            decode_player_status(bytes_field(1, b"wrong-wire"))

    def test_empty_presence_snapshot_is_suppressed(self):
        adapter = GbaMmoAdapter()
        _state, additions = adapter.handle_server_update(server_update(3))
        self.assertEqual(additions, ())

    def test_default_maps_are_isolated_and_configurable(self):
        self.assertEqual(DEFAULT_MAP_BINDINGS[1], (0xFE, 1, 0, 0))
        with self.assertRaises(ValueError):
            GbaMmoAdapter({3: (0xFF, 1, 0, 0)})
        adapter = GbaMmoAdapter({3: (1, 0, 4, -2)})
        frame = adapter.handle_server_update(server_update(3))[0]
        self.assertIsNone(frame)
        frame = adapter.handle_player_status(player_status(240, 128, 1))
        self.assertIsNotNone(frame)
        decoded = N.Reader().feed(frame)[0][1]["state"]
        self.assertEqual((decoded.group, decoded.num), (1, 0))
        self.assertEqual((decoded.x, decoded.y, decoded.facing), (19, 6, 2))

    def test_authoritative_server_position_seeds_login_and_map_teleport(self):
        adapter = GbaMmoAdapter()
        initial = server_update(3) + bytes_field(4, player_status(240, 256, 1))
        state_frame, _additions = adapter.handle_server_update(initial)
        state = N.Reader().feed(state_frame)[0][1]["state"]
        self.assertEqual((state.group, state.num, state.x, state.y, state.facing),
                         (0xFE, 3, 15, 16, 2))

        # Server position updates omit direction; preserve the last known one.
        teleport = server_update(2) + bytes_field(4, field(1, 320) + field(2, 400))
        state_frame, _additions = adapter.handle_server_update(teleport)
        state = N.Reader().feed(state_frame)[0][1]["state"]
        self.assertEqual((state.group, state.num, state.x, state.y, state.facing),
                         (0xFE, 2, 20, 25, 2))

    def test_player_state_and_remote_world_object_translation(self):
        adapter = GbaMmoAdapter()
        state_frame = adapter.handle_server_update(server_update(3))[0]
        self.assertIsNone(state_frame)
        state_frame = adapter.handle_player_status(player_status(240, 256, 1))
        self.assertEqual(N.Reader().feed(state_frame)[0][0], N.STATE)
        local = N.Reader().feed(state_frame)[0][1]["state"]
        self.assertEqual((local.group, local.num, local.x, local.y, local.facing),
                         (0xFE, 3, 15, 16, 2))

        # Position may be sent before WELCOME on the separate presence socket.
        # Assigning the MMO player id must not resend an unchanged position.
        adapter.handle_mmo_bytes(N.encode(N.WELCOME, pid=0, maxp=16))
        remote = N.State(0xFE, 3, 16, 18, 1, 0, 0)
        adapter.handle_mmo_bytes(N.encode(N.PLAYER, pid=1, state=remote))
        state_frame, additions = adapter.handle_server_update(server_update(3))
        self.assertIsNone(state_frame)
        self.assertEqual(len(additions), 1)
        update = additions[0]
        self.assertLessEqual(len(update), MAX_SERVER_UPDATE_BYTES)
        self.assertEqual([v for n, w, v in _iter_fields(update) if n == 6 and w == 0],
                         [3])
        objects = nested_fields(update, 1)
        self.assertEqual(len(objects), 1)
        obj = {n: v for n, w, v in _iter_fields(objects[0]) if w == 0}
        self.assertEqual(obj[1], REMOTE_OBJECT_BASE | 1)
        self.assertEqual((obj[2], obj[3]), (256, 288))
        self.assertEqual(obj[4], 16)  # south-facing player sprite
        self.assertEqual(obj[5], 10)  # TALL_16x32

    def test_gone_and_map_change_emit_removed_world_object_ids(self):
        adapter = GbaMmoAdapter()
        adapter.handle_server_update(server_update(3))
        remote = N.State(0xFE, 3, 10, 10, 4, 0, 0)
        adapter.handle_mmo_bytes(N.encode(N.PLAYER, pid=2, state=remote))
        _state, first = adapter.handle_server_update(server_update(3))
        self.assertEqual(len(nested_fields(first[0], 1)), 1)

        adapter.handle_mmo_bytes(N.encode(N.GONE, pid=2))
        _state, gone = adapter.handle_server_update(server_update(3))
        removed = [v for n, w, v in _iter_fields(gone[0]) if n == 10 and w == 0]
        self.assertEqual(removed, [REMOTE_OBJECT_BASE | 2])

        adapter.handle_mmo_bytes(N.encode(N.PLAYER, pid=2, state=remote))
        adapter.handle_server_update(server_update(3))
        _state, changed_map = adapter.handle_server_update(server_update(2))
        removed = [v for n, w, v in _iter_fields(changed_map[0]) if n == 10 and w == 0]
        self.assertEqual(removed, [REMOTE_OBJECT_BASE | 2])

    def test_authoritative_place_becomes_gblink_player_status(self):
        adapter = GbaMmoAdapter()
        adapter.handle_server_update(server_update(3))
        place = N.State(0xFE, 3, 18, 20, 4, 0, 0)
        adapter.handle_mmo_bytes(N.encode(N.PLACE, state=place))
        _state, additions = adapter.handle_server_update(server_update(3))
        corrections = nested_fields(additions[-1], 4)
        self.assertEqual(len(corrections), 1)
        decoded = decode_player_status(corrections[0])
        self.assertEqual((decoded.x, decoded.y, decoded.direction), (288, 320, 4))

    def test_place_epoch_is_acknowledged_only_after_corrected_position(self):
        adapter = GbaMmoAdapter()
        adapter.handle_server_update(server_update(3))
        adapter.handle_player_status(player_status(80, 96, 1))
        place = N.State(0xFE, 3, 6, 6, 2, 0, 0)
        adapter.handle_mmo_bytes(N.encode(N.PLACE, state=place, epoch=7))

        _state, first = adapter.handle_server_update(server_update(3))
        self.assertEqual(len(nested_fields(first[-1], 4)), 1)
        _state, repeated = adapter.handle_server_update(server_update(3))
        self.assertEqual(len(nested_fields(repeated[-1], 4)) if repeated else 0, 0)

        self.assertIsNone(adapter.handle_player_status(player_status(80, 96, 1)))
        # Facing may change while the authoritative tile correction is
        # being applied; the epoch is about the tile, not the direction.
        corrected = adapter.handle_player_status(player_status(96, 96, 4))
        decoded = N.Reader().feed(corrected)[0][1]
        self.assertEqual(decoded["epoch"], 7)
        self.assertEqual((decoded["state"].x, decoded["state"].y), (6, 6))
        self.assertEqual(decoded["state"].facing, 4)
        self.assertIsNone(adapter.pending_correction)

    def test_remote_player_limit_and_payload_size(self):
        adapter = GbaMmoAdapter()
        adapter.handle_server_update(server_update(3))
        for pid in range(1, 16):
            state = N.State(0xFE, 3, pid, pid + 1, 1, 0, 0)
            adapter.handle_mmo_bytes(N.encode(N.PLAYER, pid=pid, state=state))
        _state, updates = adapter.handle_server_update(server_update(3))
        self.assertLessEqual(len(nested_fields(updates[0], 1)), MAX_REMOTE_PLAYERS)
        self.assertLessEqual(len(updates[0]), MAX_SERVER_UPDATE_BYTES)

    def test_protobuf_parser_rejects_truncated_length_delimited_fields(self):
        with self.assertRaises(ProtobufError):
            list(_iter_fields(b"\x0a\x05ab"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
