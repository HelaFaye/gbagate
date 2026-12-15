"""mmo_net.py -- the shared overworld's board <-> server messages, in Python
(src/mmo_net.h has the layout; test/test_mmo.c checks the C side).

SLIP-framed: END, type, body, CRC16-CCITT-FALSE over type and body (LE), END.
"""
import struct

END, ESC, ESC_END, ESC_ESC = 0xC0, 0xDB, 0xDC, 0xDD
HELLO, STATE, WELCOME, PLAYER, GONE, PLACE = 0x01, 0x02, 0x81, 0x82, 0x83, 0x84
# Where everyone is, a screen at a time (doc/MMO.md, "Interest"): asked when
# the player opens the region map, a page at a time. WHERE carries the index
# of the first screen wanted (0 to start); the answer is up to SEEN_PAGE SEEN,
# one per screen with players on it (map, screen column and row, how many),
# then SEEN_END: the players in all, and the index to ask for next, or
# SEEN_DONE. Not in the C codec yet.
WHERE, SEEN, SEEN_END = 0x03, 0x85, 0x86
SEEN_PAGE, SEEN_DONE = 32, 0xFFFF
# Put-back count (doc/MMO.md, "Latency"): MN_PLACE may carry one more byte,
# the server's count of put-backs for that board, and MN_STATE the count of
# the last one the board applied, so a step sent before the board heard
# MN_PLACE can never end the put-back. Optional: without the byte both are
# as before (the C codec does not send it yet).


def crc16(data):
    c = 0xFFFF
    for b in data:
        c ^= b << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x1021) & 0xFFFF if c & 0x8000 else (c << 1) & 0xFFFF
    return c


class State:
    """Where a player is: map (group, num), tile, facing, elevation, gender."""
    FMT = '<BBhhBBB'

    def __init__(self, group=0, num=0, x=0, y=0, facing=1, elevation=0, gender=0):
        self.group, self.num, self.x, self.y = group, num, x, y
        self.facing, self.elevation, self.gender = facing, elevation, gender

    def pack(self):
        return struct.pack(self.FMT, self.group, self.num, self.x, self.y, self.facing,
                           self.elevation, self.gender)

    @classmethod
    def unpack(cls, b):
        return cls(*struct.unpack(cls.FMT, b))

    def map(self):
        return (self.group, self.num)

    def key(self):
        return (self.group, self.num, self.x, self.y, self.facing, self.elevation, self.gender)

    def __eq__(self, o):
        return isinstance(o, State) and self.key() == o.key()

    def __repr__(self):
        return 'State(map=%d.%d, %d,%d, facing %d)' % (self.group, self.num, self.x, self.y, self.facing)


def encode(mtype, pid=0, state=None, version=1, maxp=16, seen=None, total=0, start=0, next_=SEEN_DONE,
           epoch=None):
    if mtype == HELLO:
        body = bytes([HELLO, version])
    elif mtype == STATE:
        body = bytes([STATE]) + state.pack() + (bytes([epoch & 0xFF]) if epoch is not None else b'')
    elif mtype == WELCOME:
        body = bytes([WELCOME, pid, maxp])
    elif mtype == PLAYER:
        body = bytes([PLAYER, pid]) + state.pack()
    elif mtype == GONE:
        body = bytes([GONE, pid])
    elif mtype == PLACE:
        body = bytes([PLACE]) + state.pack() + (bytes([epoch & 0xFF]) if epoch is not None else b'')
    elif mtype == WHERE:
        body = bytes([WHERE]) + struct.pack('<H', start)
    elif mtype == SEEN:
        group, num, cx, cy, count = seen
        body = bytes([SEEN]) + struct.pack('<BBBBH', group, num, cx, cy, count)
    elif mtype == SEEN_END:
        body = bytes([SEEN_END]) + struct.pack('<HH', total, next_)
    else:
        raise ValueError(mtype)
    raw = body + struct.pack('<H', crc16(body))
    out = bytearray([END])
    for b in raw:
        if b == END:
            out += bytes([ESC, ESC_END])
        elif b == ESC:
            out += bytes([ESC, ESC_ESC])
        else:
            out.append(b)
    out.append(END)
    return bytes(out)


def decode(raw):
    """(type, fields) or None for a bad frame."""
    if len(raw) < 3 or crc16(raw[:-2]) != struct.unpack('<H', raw[-2:])[0]:
        return None
    t, b = raw[0], raw[1:-2]
    if t == HELLO and len(b) == 1:
        return t, {'version': b[0]}
    if t == STATE and len(b) in (9, 10):
        return t, {'state': State.unpack(b[:9]), 'epoch': b[9] if len(b) == 10 else None}
    if t == WELCOME and len(b) == 2:
        return t, {'pid': b[0], 'max': b[1]}
    if t == PLAYER and len(b) == 10:
        return t, {'pid': b[0], 'state': State.unpack(b[1:])}
    if t == GONE and len(b) == 1:
        return t, {'pid': b[0]}
    if t == PLACE and len(b) in (9, 10):
        return t, {'state': State.unpack(b[:9]), 'epoch': b[9] if len(b) == 10 else None}
    if t == WHERE and len(b) == 2:
        return t, {'start': struct.unpack('<H', b)[0]}
    if t == SEEN and len(b) == 6:
        return t, {'seen': struct.unpack('<BBBBH', b)}
    if t == SEEN_END and len(b) == 4:
        total, nxt = struct.unpack('<HH', b)
        return t, {'total': total, 'next': nxt}
    return None


class Reader:
    def __init__(self):
        self.buf, self.esc, self.bad = bytearray(), False, 0

    def feed(self, data):
        """Messages completed by these bytes."""
        out = []
        for b in data:
            if b == END:
                if self.buf:
                    m = decode(bytes(self.buf))
                    if m:
                        out.append(m)
                    else:
                        self.bad += 1
                self.buf, self.esc = bytearray(), False
            elif b == ESC:
                self.esc = True
            else:
                if self.esc:
                    b = END if b == ESC_END else ESC if b == ESC_ESC else b
                    self.esc = False
                self.buf.append(b)
        return out
