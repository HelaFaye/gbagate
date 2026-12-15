"""emerald_world.py -- Emerald's maps as the game's collision sees them, read
from the player's own ROM (doc/MMO.md, "Collision on the server").

Nothing from the ROM is stored: the server reads it when it starts, through
pret/pokeemerald's linker symbols (test/mgba/fetch_symbols.sh puts them, and
the metatile behaviour names, in build/ref).

What the server needs to walk a player the way the game would
(pokeemerald src/event_object_movement.c, GetCollisionAtCoords, and
src/field_player_avatar.c, CheckForObjectEventCollision):
  - each map's grid: per tile, collision (bits 10-11 of the block), elevation
    (12-15) and the metatile's behaviour, from the layout's primary or
    secondary tileset (ids under 512 are primary);
  - the map's connections, so a step off one edge lands on the next map;
  - its warps (doors, stairs, arrows) and its object events' home tiles, for
    the simulated crowd to keep off.

Coordinates here are the game's, as the agent reports them: map tiles plus
MAP_OFFSET (7), the margin of its backup map buffer.

    python3 -I qemu/emerald_world.py <emerald.gba> [group.num ...]

prints the maps' sizes and connections, and draws the named ones.
"""
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REF = os.path.join(ROOT, 'build', 'ref')

MAP_OFFSET = 7
ROM_BASE = 0x08000000
PRIMARY_METATILES = 512
SOUTH, NORTH, WEST, EAST = 1, 2, 3, 4
DELTA = {SOUTH: (0, 1), NORTH: (0, -1), WEST: (-1, 0), EAST: (1, 0)}
ELEVATION_TRANSITION, ELEVATION_MULTI_LEVEL = 0, 15

# Why a step is refused, as GetCollisionAtCoords and the player's checks say.
OK, OUTSIDE, WALL, DIRECTION, ELEVATION, LEDGE = 'ok', 'outside', 'wall', 'direction', 'elevation', 'ledge'

# Behaviours the simulated crowd walks on: plain ground. Water, ledges,
# forced movement (ice, currents, slides), warps and the rest are left to
# real players, whose games apply their own rules.
CROWD_GROUND = ('MB_NORMAL', 'MB_TALL_GRASS', 'MB_LONG_GRASS', 'MB_SHORT_GRASS', 'MB_SAND',
                'MB_ASHGRASS', 'MB_FOOTPRINTS', 'MB_CAVE', 'MB_NO_RUNNING', 'MB_INDOOR_ENCOUNTER',
                'MB_LONG_GRASS_SOUTH_EDGE', 'MB_DEEP_SAND')


def load_symbols(path=None):
    path = path or os.path.join(REF, 'pokeemerald.sym')
    if not os.path.exists(path):
        raise SystemExit('%s not found: run test/mgba/fetch_symbols.sh' % path)
    addr, by_addr = {}, {}
    with open(path) as f:
        for line in f:
            p = line.split()
            if len(p) >= 4:
                a = int(p[0], 16)
                addr[p[3]] = a
                by_addr.setdefault(a, p[3])
    return addr, by_addr


def load_behaviors(path=None):
    """MB_* name -> value, from pokeemerald's enum (one name a line, from 0)."""
    path = path or os.path.join(REF, 'metatile_behaviors.h')
    if not os.path.exists(path):
        raise SystemExit('%s not found: run test/mgba/fetch_symbols.sh' % path)
    text = open(path).read()
    body = text[text.index('enum {') + 6:text.index('};')]
    names = []
    for line in body.splitlines():
        line = line.split('//')[0].strip().rstrip(',')
        if line:
            if line == 'NUM_METATILE_BEHAVIORS':
                break
            if not re.fullmatch(r'MB_\w+', line):
                raise ValueError('unexpected line in metatile_behaviors.h: %r' % line)
            names.append(line)
    return {n: i for i, n in enumerate(names)}


class Map:
    def __init__(self, world, group, num, header):
        rom = world
        self.group, self.num = group, num
        self.name = world.by_addr.get(header, '%d.%d' % (group, num))
        (layout, events, _scripts, conns, _music, _layout_id, self.mapsec, _cave, _weather,
         self.map_type) = struct.unpack('<IIIIHHBBBB', rom.read(header, 24))
        self.width, self.height, _border, blocks, prim, sec = struct.unpack('<iiIIII', rom.read(layout, 24))
        n = self.width * self.height
        self.blocks = struct.unpack('<%dH' % n, rom.read(blocks, 2 * n))
        self.attrs = (rom.attributes(prim, PRIMARY_METATILES), rom.attributes(sec, 1024 - PRIMARY_METATILES))
        self.connections = []                    # (direction, offset, (group, num))
        if conns:
            count, table = struct.unpack('<iI', rom.read(conns, 8))
            for i in range(count):
                d, off, g, m = struct.unpack('<BxxxiBBxx', rom.read(table + 12 * i, 12))
                self.connections.append((d, off, (g, m)))
        nobj, nwarp, _ncoord, _nbg, objs, warps = struct.unpack('<BBBBII', rom.read(events, 12))
        self.warps = set()                       # game coordinates
        for i in range(nwarp):
            x, y = struct.unpack('<hh', rom.read(warps + 8 * i, 4))
            self.warps.add((x + MAP_OFFSET, y + MAP_OFFSET))
        self.objects = set()
        for i in range(nobj):
            x, y = struct.unpack('<hh', rom.read(objs + 24 * i + 4, 4))
            self.objects.add((x + MAP_OFFSET, y + MAP_OFFSET))

    def key(self):
        return (self.group, self.num)

    def inside(self, x, y):
        """Game coordinates on this map's own tiles."""
        return MAP_OFFSET <= x < self.width + MAP_OFFSET and MAP_OFFSET <= y < self.height + MAP_OFFSET

    def tile(self, x, y):
        """(collision, elevation, behaviour) at game coordinates on the map."""
        b = self.blocks[(x - MAP_OFFSET) + self.width * (y - MAP_OFFSET)]
        mt = b & 0x3FF
        attrs = self.attrs[0] if mt < PRIMARY_METATILES else self.attrs[1]
        i = mt if mt < PRIMARY_METATILES else mt - PRIMARY_METATILES
        behavior = attrs[i] & 0xFF if i < len(attrs) else 0
        return (b >> 10) & 3, b >> 12, behavior

    def __repr__(self):
        return '%s (%d.%d, %dx%d)' % (self.name, self.group, self.num, self.width, self.height)


class World:
    def __init__(self, rom_path, sym_path=None, mb_path=None):
        with open(rom_path, 'rb') as f:
            self.rom = f.read()
        if self.rom[0xAC:0xB0] != b'BPEE':
            raise ValueError('%s is not Pokemon Emerald (game code %r)' % (rom_path, self.rom[0xAC:0xB0]))
        self.sym, self.by_addr = load_symbols(sym_path)
        self.mb = load_behaviors(mb_path)
        self.mb_name = {v: k for k, v in self.mb.items()}
        self._attr_cache = {}
        self.ground = {self.mb[n] for n in CROWD_GROUND}
        blocked = lambda *names: {self.mb[n] for n in names}
        # gDirectionBlockedMetatileFuncs: the target tile's behaviour, by
        # the direction of the step (DIR_SOUTH 1 checks IsNorthBlocked...).
        north = blocked('MB_IMPASSABLE_NORTH', 'MB_IMPASSABLE_NORTHEAST', 'MB_IMPASSABLE_NORTHWEST',
                        'MB_IMPASSABLE_SOUTH_AND_NORTH')
        south = blocked('MB_IMPASSABLE_SOUTH', 'MB_IMPASSABLE_SOUTHEAST', 'MB_IMPASSABLE_SOUTHWEST',
                        'MB_IMPASSABLE_SOUTH_AND_NORTH')
        east = blocked('MB_IMPASSABLE_EAST', 'MB_IMPASSABLE_NORTHEAST', 'MB_IMPASSABLE_SOUTHEAST',
                       'MB_IMPASSABLE_WEST_AND_EAST', 'MB_SECRET_BASE_BREAKABLE_DOOR')
        west = blocked('MB_IMPASSABLE_WEST', 'MB_IMPASSABLE_NORTHWEST', 'MB_IMPASSABLE_SOUTHWEST',
                       'MB_IMPASSABLE_WEST_AND_EAST', 'MB_SECRET_BASE_BREAKABLE_DOOR')
        self.into_blocked = {SOUTH: north, NORTH: south, WEST: east, EAST: west}
        # gOppositeDirectionBlockedMetatileFuncs: the tile being left.
        self.out_blocked = {SOUTH: south, NORTH: north, WEST: west, EAST: east}
        self.ledge = {SOUTH: self.mb['MB_JUMP_SOUTH'], NORTH: self.mb['MB_JUMP_NORTH'],
                      WEST: self.mb['MB_JUMP_WEST'], EAST: self.mb['MB_JUMP_EAST']}
        groups = sorted((a, n) for n, a in self.sym.items() if n.startswith('gMapGroup_'))
        table = self.sym['gMapGroups']
        ends = [a for a, _ in groups[1:]] + [table]
        self.group_sizes = []
        for i, (a, _n) in enumerate(groups):
            if self.u32(table + 4 * i) != a:
                raise ValueError('gMapGroups[%d] is not %s' % (i, groups[i][1]))
            self.group_sizes.append((ends[i] - a) // 4)
        self._maps = {}

    # ---- the ROM -------------------------------------------------------

    def read(self, addr, n):
        o = addr - ROM_BASE
        if not 0 <= o <= len(self.rom) - n:
            raise ValueError('0x%08x is not in the ROM' % addr)
        return self.rom[o:o + n]

    def u32(self, addr):
        return struct.unpack('<I', self.read(addr, 4))[0]

    def attributes(self, tileset, count):
        """A tileset's metatile attributes (Emerald: u16, behaviour in bits 0-7)."""
        if not tileset:
            return ()
        if tileset not in self._attr_cache:
            attrs = self.u32(tileset + 16)
            self._attr_cache[tileset] = struct.unpack('<%dH' % count, self.read(attrs, 2 * count))
        return self._attr_cache[tileset]

    # ---- maps ----------------------------------------------------------

    def map(self, group, num=None):
        key = group if num is None else (group, num)
        if key not in self._maps:
            g, n = key
            if not (0 <= g < len(self.group_sizes) and 0 <= n < self.group_sizes[g]):
                return None
            header = self.u32(self.u32(self.sym['gMapGroups'] + 4 * g) + 4 * n)
            self._maps[key] = Map(self, g, n, header)
        return self._maps[key]

    def by_name(self, name):
        for g, size in enumerate(self.group_sizes):
            for n in range(size):
                if self.map(g, n).name == name:
                    return self.map(g, n)
        raise KeyError(name)

    def connection_at(self, m, x, y):
        """Where game coordinates (x, y) off map m are, through its
        connections: (map, x, y) in that map's coordinates, or None
        (GetMapBorderIdAt's CONNECTION_INVALID).

        As InitBackupMapLayoutConnections fills the game's map buffer: a
        north or south connection covers the rows above or below the map
        across their whole width, the corners too, as far as the connected
        map reaches; west and east the columns. Where two cover a tile (a
        corner), the later in the list wins, as its copy is the later one;
        no Emerald map has a corner two connections fill differently, so
        test/mgba/world_check.py cannot tell the order."""
        w, h = m.width, m.height
        mx, my = x - MAP_OFFSET, y - MAP_OFFSET
        found = None
        for d, off, key in m.connections:
            o = self.map(key)
            if d == NORTH and my < 0:
                nx, ny = mx - off, my + o.height
            elif d == SOUTH and my >= h:
                nx, ny = mx - off, my - h
            elif d == WEST and mx < 0:
                nx, ny = mx + o.width, my - off
            elif d == EAST and mx >= w:
                nx, ny = mx - w, my - off
            else:
                continue
            if 0 <= nx < o.width and 0 <= ny < o.height:
                found = (o, nx + MAP_OFFSET, ny + MAP_OFFSET)
        return found

    def locate(self, m, x, y):
        """(map, x, y) for game coordinates relative to map m: m itself, or a
        connected map; None off every map."""
        if m.inside(x, y):
            return m, x, y
        return self.connection_at(m, x, y)

    def frame(self, src, x, y, dst):
        """src's game coordinates in dst's frame, when dst is src or connected
        to it (a player across a map border, seen from the other map), else None."""
        if src.key() == dst.key():
            return x, y
        for d, off, key in dst.connections:
            if key != src.key():
                continue
            mx, my = x - MAP_OFFSET, y - MAP_OFFSET
            if d == NORTH:
                return mx + off + MAP_OFFSET, my - src.height + MAP_OFFSET
            if d == SOUTH:
                return mx + off + MAP_OFFSET, my + dst.height + MAP_OFFSET
            if d == WEST:
                return mx - src.width + MAP_OFFSET, my + off + MAP_OFFSET
            if d == EAST:
                return mx + dst.width + MAP_OFFSET, my + off + MAP_OFFSET
        return None

    def check_step(self, m, x, y, elevation, d):
        """A walking step from (x, y) on map m, at the player's elevation, in
        direction d, as the game's collision checks it. (reason, where):
        reason OK with where = (map, x, y, new elevation), else why not."""
        dx, dy = DELTA[d]
        at = self.locate(m, x + dx, y + dy)
        if at is None:
            return OUTSIDE, None
        tm, tx, ty = at
        collision, z, behavior = tm.tile(tx, ty)
        # CheckForObjectEventCollision: a ledge facing this way is jumped,
        # whatever the collision says (ledge tiles have the wall bit set).
        if behavior == self.ledge[d]:
            return LEDGE, None                   # two tiles, not a step
        if collision:
            return WALL, None
        _c, _z, here = m.tile(x, y) if m.inside(x, y) else (0, 0, 0)
        if behavior in self.into_blocked[d] or here in self.out_blocked[d]:
            return DIRECTION, None
        if elevation != ELEVATION_TRANSITION and z not in (ELEVATION_TRANSITION, ELEVATION_MULTI_LEVEL) \
                and z != elevation:
            return ELEVATION, None
        # ObjectEventUpdateElevation: the tile's, unless it is 15.
        return OK, (tm, tx, ty, elevation if z == ELEVATION_MULTI_LEVEL else z)

    def crowd_ok(self, m, x, y):
        """A tile the simulated crowd may stand on: plain ground, no warp, no
        object event's home."""
        _c, _z, behavior = m.tile(x, y)
        return behavior in self.ground and (x, y) not in m.warps and (x, y) not in m.objects


def draw(world, m):
    rows = []
    for y in range(MAP_OFFSET, m.height + MAP_OFFSET):
        row = ''
        for x in range(MAP_OFFSET, m.width + MAP_OFFSET):
            c, z, b = m.tile(x, y)
            if (x, y) in m.warps:
                row += 'W'
            elif world.mb_name.get(b, '').startswith('MB_JUMP'):
                row += 'v'
            elif c:
                row += '#'
            elif b in world.ground:
                row += '.' if z != 1 else '~'
            else:
                row += '~' if z == 1 else '?'
        rows.append(row)
    return '\n'.join(rows)


if __name__ == '__main__':
    w = World(sys.argv[1])
    print('%d map groups, %d maps' % (len(w.group_sizes), sum(w.group_sizes)))
    for arg in sys.argv[2:]:
        g, n = map(int, arg.split('.'))
        m = w.map(g, n)
        print(m, 'connections', [(d, off, w.map(k).name) for d, off, k in m.connections])
        print(draw(w, m))
