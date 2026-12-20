"""Translate the GB-Link GBA MMO protobuf presence subset to MMO v1.

The wire schema is checked against GB-Link/gba-mmo at
7b7e69eff8f65a5517af75a61daacc78734836a9 (2026-11-11). This module
implements only the protocol boundary; it does not copy upstream code.

The GB-Link browser client sends PlayerStatus protobufs and receives
ServerUpdate protobufs. This adapter maps those position updates to our
SLIP-framed mmo_net messages and adds remote players as WorldObjects.
The original account, inventory, NPC, resource and interaction fields are
left to the existing GB-Link server and are not reimplemented here.
"""
from dataclasses import dataclass

import mmo_net as N


# MapLocation values from GB-Link/gba-mmo/protos/network_messages.proto:
# 1=LUMBER_RIDGE, 2=VAR_ROCK, 3=TOWN. By default they occupy a disjoint
# namespace. A deployment may bind a GB-Link map to a verified common map.
DEFAULT_MAP_BINDINGS = {
    1: (0xFE, 1, 0, 0),
    2: (0xFE, 2, 0, 0),
    3: (0xFE, 3, 0, 0),
}
PIXELS_PER_TILE = 16
MMO_MAX_PLAYERS = 16
MAX_PROTOBUF_BYTES = 1024
MAX_SERVER_UPDATE_BYTES = 508
MAX_REMOTE_PLAYERS = MMO_MAX_PLAYERS - 1
WORLD_OBJECT_TALL_16X32 = 10  # SpriteSize.TALL_16x32 in upstream proto.
REMOTE_OBJECT_BASE = 0x40000000
OFF_MAP_GROUP = 0xFF

# GB-Link Direction enum -> our mmo_state facing:
# UP=1, DOWN=2, LEFT=3, RIGHT=4; ours: SOUTH=1, NORTH=2, WEST=3, EAST=4.
_GBLINK_TO_FACING = {0: 4, 1: 2, 2: 1, 3: 3, 4: 4}
_FACING_TO_GBLINK = {2: 1, 1: 2, 3: 3, 4: 4}
_SPRITE_BY_FACING = {2: 0, 1: 16, 3: 32, 4: 48}


class ProtobufError(ValueError):
    """Malformed or unsupported protobuf wire data."""


def _read_varint(data, offset):
    value = 0
    for shift in range(0, 70, 7):
        if offset >= len(data):
            raise ProtobufError("truncated protobuf varint")
        byte = data[offset]
        offset += 1
        if shift == 63 and byte > 1:
            raise ProtobufError("protobuf varint overflows 64 bits")
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, offset
    raise ProtobufError("protobuf varint is too long")


def _iter_fields(payload):
    """Yield (field_number, wire_type, value); reject malformed wire data."""
    payload = bytes(payload)
    if len(payload) > MAX_PROTOBUF_BYTES:
        raise ProtobufError("protobuf message exceeds adapter limit")
    offset = 0
    while offset < len(payload):
        key, offset = _read_varint(payload, offset)
        number, wire = key >> 3, key & 7
        if number == 0:
            raise ProtobufError("protobuf field number zero is invalid")
        if wire == 0:
            value, offset = _read_varint(payload, offset)
        elif wire == 1:
            end = offset + 8
            if end > len(payload):
                raise ProtobufError("truncated fixed64 protobuf field")
            value, offset = payload[offset:end], end
        elif wire == 2:
            length, offset = _read_varint(payload, offset)
            end = offset + length
            if end > len(payload):
                raise ProtobufError("truncated length-delimited protobuf field")
            value, offset = payload[offset:end], end
        elif wire == 5:
            end = offset + 4
            if end > len(payload):
                raise ProtobufError("truncated fixed32 protobuf field")
            value, offset = payload[offset:end], end
        else:
            raise ProtobufError("protobuf groups and reserved wire types are unsupported")
        yield number, wire, value


def _varint(value):
    value = int(value) & 0xFFFFFFFFFFFFFFFF
    out = bytearray()
    while value > 0x7F:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _field_varint(number, value):
    return _varint((number << 3) | 0) + _varint(value)


def _field_bytes(number, value):
    value = bytes(value)
    return _varint((number << 3) | 2) + _varint(len(value)) + value


def _int32(value):
    value &= 0xFFFFFFFF
    return value - 0x100000000 if value & 0x80000000 else value


def _single_varints(payload, numbers):
    found = {}
    for number, wire, value in _iter_fields(payload):
        if number in numbers:
            if wire != 0:
                raise ProtobufError("known varint field has the wrong wire type")
            found[number] = value
    return found


@dataclass(frozen=True)
class PlayerStatus:
    x: int
    y: int
    direction: int


def decode_player_status(payload):
    """Decode the position subset of upstream PlayerStatus.

    The upstream serial bridge pads PlayerStatus to 32-bit words. It may
    therefore append up to three zero bytes after the protobuf message.
    """
    candidate = bytes(payload)
    for padding in range(4):
        try:
            fields = _single_varints(candidate, {1, 2, 3})
            break
        except ProtobufError:
            if padding == 3 or not candidate or candidate[-1] != 0:
                raise
            candidate = candidate[:-1]
    if 1 not in fields or 2 not in fields:
        raise ProtobufError("PlayerStatus must include x and y")
    direction = fields.get(3, 0)
    if direction not in _GBLINK_TO_FACING:
        raise ProtobufError("PlayerStatus has an unsupported Direction")
    return PlayerStatus(_int32(fields[1]), _int32(fields[2]), direction)


def strip_remote_interaction(payload):
    """Remove only an MMO avatar interaction id, preserving all other bytes.

    Remote-presence WorldObjects belong to the MMO service, not GB-Link's
    WorldObjectTracker. Forwarding their synthetic ids to the original game
    server would make Player.updateWithStatus dereference a missing object.
    Unmodified protobuf fields are copied byte-for-byte, including unknown
    fields and non-canonical-but-valid varints.
    """
    data = bytes(payload)
    if len(data) > MAX_PROTOBUF_BYTES:
        raise ProtobufError("protobuf message exceeds adapter limit")
    parse_data = data
    for padding in range(4):
        try:
            output = bytearray()
            offset = 0
            while offset < len(parse_data):
                start = offset
                key, offset = _read_varint(parse_data, offset)
                number, wire = key >> 3, key & 7
                if number == 0:
                    raise ProtobufError("protobuf field number zero is invalid")
                value = None
                if wire == 0:
                    value, offset = _read_varint(parse_data, offset)
                elif wire == 1:
                    offset += 8
                elif wire == 2:
                    length, offset = _read_varint(parse_data, offset)
                    offset += length
                elif wire == 5:
                    offset += 4
                else:
                    raise ProtobufError("protobuf groups and reserved wire types are unsupported")
                if offset > len(parse_data):
                    raise ProtobufError("truncated protobuf field")
                if not (number == 4 and wire == 0 and
                        REMOTE_OBJECT_BASE <= value < REMOTE_OBJECT_BASE + MMO_MAX_PLAYERS):
                    output.extend(parse_data[start:offset])
            break
        except ProtobufError:
            if padding == 3 or not parse_data or parse_data[-1] != 0:
                raise
            parse_data = parse_data[:-1]
    # If the reserved interaction id was the only protobuf field, return
    # empty so the gateway drops this malformed no-position update instead
    # of letting GB-Link interpret absent x/y as its default coordinates.
    if not output:
        return b""
    # Preserve the original serial-word padding after filtering.
    output.extend(data[len(parse_data):])
    return bytes(output)


def decode_server_update_map(payload):
    """Return upstream ServerUpdate.currentMap, or None when absent/unknown."""
    fields = _single_varints(payload, {6})
    if 6 not in fields:
        return None
    # Preserve unknown enum numbers: GbaMmoAdapter will move the
    # player to its per-session synthetic map and clear the previous avatar.
    return fields[6]


def _encode_player_status(x, y, direction):
    return (_field_varint(1, x) + _field_varint(2, y) +
            _field_varint(3, direction))


def _encode_world_object(object_id, x, y, facing):
    sprite_id = _SPRITE_BY_FACING.get(facing, 0)
    value = (
        _field_varint(1, object_id) +
        _field_varint(2, x) +
        _field_varint(3, y) +
        _field_varint(4, sprite_id) +
        _field_varint(5, WORLD_OBJECT_TALL_16X32)
    )
    return _field_bytes(1, value)


def _remote_object_id(pid):
    if not 0 <= int(pid) < MMO_MAX_PLAYERS:
        raise ValueError("MMO player id is outside the v1 board limit")
    return REMOTE_OBJECT_BASE | int(pid)


def _state_key(state):
    return (state.group, state.num, state.x, state.y, state.facing,
            state.elevation, state.gender)


class GbaMmoAdapter:
    """Stateful adapter for one GB-Link GBA MMO client.

    map_bindings maps the upstream MapLocation enum to
    (mmo_group, mmo_map_num, tile_offset_x, tile_offset_y). Defaults isolate
    GB-Link's three maps in group 0xFE. Supply explicit, verified bindings
    before allowing different games to share a map.
    """

    def __init__(self, map_bindings=None, pixels_per_tile=PIXELS_PER_TILE,
                 off_map_num=None):
        bindings = DEFAULT_MAP_BINDINGS if map_bindings is None else map_bindings
        if not isinstance(bindings, dict) or not bindings:
            raise ValueError("map_bindings must be a non-empty dictionary")
        normalized = {}
        reverse = set()
        for game_map, binding in bindings.items():
            if int(game_map) not in (1, 2, 3):
                raise ValueError("unsupported GB-Link MapLocation")
            if len(binding) != 4:
                raise ValueError("map binding must be (group, number, x_offset, y_offset)")
            group, number, offset_x, offset_y = (int(v) for v in binding)
            if not 0 <= group <= 255 or not 0 <= number <= 255:
                raise ValueError("MMO map group and number must be bytes")
            if group == OFF_MAP_GROUP:
                raise ValueError("MMO map group 0xFF is reserved for unmapped sessions")
            if (group, number) in reverse:
                raise ValueError("each GB-Link map must bind to a distinct MMO map")
            reverse.add((group, number))
            normalized[int(game_map)] = (group, number, offset_x, offset_y)
        if not isinstance(pixels_per_tile, int) or pixels_per_tile <= 0:
            raise ValueError("pixels_per_tile must be a positive integer")
        if off_map_num is not None and not 0 <= int(off_map_num) <= 255:
            raise ValueError("off_map_num must be a byte")
        self.map_bindings = normalized
        self.pixels_per_tile = pixels_per_tile
        self.off_map_num = None if off_map_num is None else int(off_map_num)
        self.pid = None
        self.map_id = None
        self.position = None
        self.last_state_sent = None
        self.remote = {}
        self.visible_object_ids = set()
        self.pending_correction = None
        self.pending_epoch = None
        self.pending_map_id = None
        self.correction_sent = False
        self.net_reader = N.Reader()

    def _binding(self):
        if self.map_id is None:
            return None
        return self.map_bindings.get(self.map_id)

    def _local_state(self):
        if self.position is None or self.map_id is None:
            return None
        binding = self._binding()
        status = self.position
        facing = _GBLINK_TO_FACING[status.direction]
        if binding is None:
            # Move the client out of its previous world/map. Give each
            # ordinary-mode player a distinct synthetic map to avoid
            # same-tile collision with other unmapped clients.
            off_map_num = self.off_map_num
            if off_map_num is None:
                off_map_num = self.pid
            if off_map_num is None:
                return None
            return N.State(OFF_MAP_GROUP, off_map_num, 0, 0, facing, 0, 0)
        group, number, offset_x, offset_y = binding
        scale = self.pixels_per_tile
        tile_x = status.x // scale + offset_x
        tile_y = status.y // scale + offset_y
        if not (-32768 <= tile_x <= 32767 and -32768 <= tile_y <= 32767):
            raise ProtobufError("GB-Link coordinates exceed MMO v1 signed-tile range")
        return N.State(group, number, tile_x, tile_y, facing, 0, 0)

    def _clear_pending_correction(self):
        self.pending_correction = None
        self.pending_epoch = None
        self.pending_map_id = None
        self.correction_sent = False

    def handle_player_status(self, payload):
        """Consume PlayerStatus; acknowledge MN_PLACE only after it is applied."""
        status = decode_player_status(payload)
        if self.pending_correction is not None:
            expected = self.pending_correction
            if self.map_id != self.pending_map_id:
                self._clear_pending_correction()
            elif (status.x, status.y) != (expected.x, expected.y):
                # This may be an in-flight pre-correction step. Do not let it
                # clear the server's put-back state or overwrite the old tile.
                return None
            else:
                self.position = status
                state = self._local_state()
                if state is None:
                    return None
                frame = N.encode(N.STATE, state=state, epoch=self.pending_epoch)
                self.last_state_sent = _state_key(state)
                self._clear_pending_correction()
                return frame
        self.position = status
        return self._state_frame_if_changed()

    def _state_frame_if_changed(self):
        state = self._local_state()
        if state is None:
            return None
        key = _state_key(state)
        if key == self.last_state_sent:
            return None
        self.last_state_sent = key
        return N.encode(N.STATE, state=state)

    def handle_mmo_bytes(self, payload):
        """Consume SLIP-framed MMO v1 messages from the shared overworld."""
        for message_type, fields in self.net_reader.feed(payload):
            if message_type == N.WELCOME:
                # The player position can reach the presence service before
                # MN_WELCOME because login and presence use separate sockets.
                # The gateway already assigns a unique synthetic map for
                # unmapped sessions, so changing the server PID does not
                # invalidate the last position frame or require a resend.
                self.pid = fields["pid"]
            elif message_type == N.PLAYER:
                pid = fields["pid"]
                if pid != self.pid:
                    self.remote[pid] = fields["state"]
            elif message_type == N.GONE:
                self.remote.pop(fields["pid"], None)
            elif message_type == N.PLACE:
                state = fields["state"]
                binding = self._binding()
                if binding is None or (state.group, state.num) != binding[:2]:
                    continue
                offset_x, offset_y = binding[2], binding[3]
                scale = self.pixels_per_tile
                direction = _FACING_TO_GBLINK.get(state.facing)
                if direction is None:
                    continue
                self.pending_correction = PlayerStatus(
                    (state.x - offset_x) * scale,
                    (state.y - offset_y) * scale,
                    direction
                )
                self.pending_epoch = fields.get("epoch")
                self.pending_map_id = self.map_id
                self.correction_sent = False

    def _presence_update(self):
        binding = self._binding()
        if binding is None:
            removed = sorted(self.visible_object_ids)
            self.visible_object_ids.clear()
            if not removed:
                return None
            return b"".join(_field_varint(10, object_id) for object_id in removed)

        group, number, offset_x, offset_y = binding
        own = self._local_state()
        candidates = []
        for pid, state in self.remote.items():
            if pid == self.pid or (state.group, state.num) != (group, number):
                continue
            distance = 0 if own is None else (
                abs(state.x - own.x) + abs(state.y - own.y)
            )
            candidates.append((distance, pid, state))
        candidates.sort(key=lambda item: (item[0], item[1]))
        candidates = candidates[:MAX_REMOTE_PLAYERS]

        active = {}
        for _distance, pid, state in candidates:
            object_id = _remote_object_id(pid)
            x = (state.x - offset_x) * self.pixels_per_tile
            y = (state.y - offset_y) * self.pixels_per_tile
            active[object_id] = _encode_world_object(
                object_id, x, y, state.facing
            )

        removed = sorted(self.visible_object_ids - set(active))
        if not active and not removed:
            return None
        fields = bytearray(_field_varint(6, self.map_id))
        for encoded in active.values():
            fields.extend(encoded)
        for object_id in removed:
            fields.extend(_field_varint(10, object_id))

        # The upstream GBA bridge has a 508-byte protobuf payload ceiling.
        # Keep the upstream game update separate and fit only our additive
        # presence frame into that existing budget.
        while len(fields) > MAX_SERVER_UPDATE_BYTES and active:
            object_id = next(reversed(active))
            del active[object_id]
            removed = sorted(self.visible_object_ids - set(active))
            fields = bytearray(_field_varint(6, self.map_id))
            for encoded in active.values():
                fields.extend(encoded)
            for old_id in removed:
                fields.extend(_field_varint(10, old_id))
        if len(fields) > MAX_SERVER_UPDATE_BYTES:
            raise ProtobufError("presence/removal update exceeds the GBA payload limit")
        self.visible_object_ids = set(active)
        return bytes(fields)

    def handle_server_update(self, payload):
        """Consume an upstream ServerUpdate.

        Returns (mmo_state_frame_or_none, additive_gba_updates). The caller
        must forward the original payload unchanged to preserve GB-Link's
        inventory, skills, messages, interfaces, NPCs and resource state,
        then send each additive update returned here.
        """
        map_id = decode_server_update_map(payload)
        if map_id is not None:
            if (self.pending_correction is not None and
                    map_id != self.pending_map_id):
                self._clear_pending_correction()
            self.map_id = map_id

        # GB-Link sets ServerUpdate.player_status on initial login and
        # authoritative teleports. It is absent on ordinary movement ticks.
        for number, wire, value in _iter_fields(payload):
            if number == 4 and wire == 2:
                authoritative = decode_player_status(value)
                if self.position is not None:
                    fields = _single_varints(value, {1, 2, 3})
                    if 3 not in fields:
                        authoritative = PlayerStatus(
                            authoritative.x, authoritative.y,
                            self.position.direction
                        )
                self.position = authoritative
                break

        state_frame = (None if self.pending_correction is not None
                       else self._state_frame_if_changed())
        additions = []
        presence = self._presence_update()
        if presence is not None:
            additions.append(presence)
        if (self.pending_correction is not None and not self.correction_sent and
                self.map_id == self.pending_map_id):
            correction = self.pending_correction
            correction_frame = (
                _field_bytes(4, _encode_player_status(
                    correction.x, correction.y, correction.direction
                )) +
                _field_varint(6, self.map_id)
            )
            if len(correction_frame) <= MAX_SERVER_UPDATE_BYTES:
                additions.append(correction_frame)
                self.correction_sent = True
        return state_frame, tuple(additions)
