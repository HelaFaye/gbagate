"""world_check.py -- the server's map reader (qemu/emerald_world.py) against
the game itself, on mGBA.

    python3 -I test/mgba/world_check.py <emerald.gba> <out-dir> [map name ...]

For each map in MAPS the game warps there (townspeople and map scripts
quieted, as overworld_sync.py does), and the test compares:
  - the game's own map buffer (gBackupMapLayout), tile by tile, with what
    the reader says is at each spot: the map's blocks, past its edges the
    connected maps' (MAP_OFFSET tiles of them, as the game loads them), and
    MAPGRID_UNDEFINED where it says there is no map;
  - the game's layout pointer (gMapHeader) with the reader's;
  - every walking step from every tile of the map, in all four directions,
    as the game's own GetCollisionAtCoords and GetLedgeJumpDirection judge
    it from there (the player put on that tile at that tile's elevation,
    not tracked by the camera), with the reader's check_step.

Each check fails when the reader is wrong: a wrong connection offset, a
swapped direction table, a wrong behaviour from the wrong tileset, the
elevation rule. A step the game refuses for an object event in the way
(an NPC the quieting missed) is not counted.
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, 'qemu'))
import emerald as E            # noqa: E402
import emerald_world as W      # noqa: E402
import link4 as L4             # noqa: E402
import overworld_sync as OS    # noqa: E402

# Towns and routes from Littleroot to Rustboro: connections on every side,
# ledges (Routes 101-104), water (Routes 103, 104), trees, doors; and the
# maps whose connections are offset (east and west from Route 102 on, north
# from Verdanturf Town, south from Route 106). Then two
# maps with tiles passable only some ways (MB_IMPASSABLE_*): the contest
# hall's stage, Victory Road's rock edges. (Not Shoal Cave: its map script
# sets metatiles when it loads, which the reader, reading the ROM's layout,
# does not see. doc/MMO.md, "Collision on the server".)
MAPS = ('Route103', 'LittlerootTown', 'Route101', 'OldaleTown', 'Route102', 'PetalburgCity',
        'Route104', 'RustboroCity', 'VerdanturfTown', 'Route106', 'LilycoveCity_ContestHall',
        'VictoryRoad_1F')

WARP = OS.WARP
RESULTS = E.FREE_EWRAM + 0xA00          # 0x600 bytes: rows up to 383 tiles

# One row of source tiles: the player stands on each in turn, at its
# elevation, and each direction's step is judged. One byte a step:
# GetCollisionAtCoords's answer, 0x80 if GetLedgeJumpDirection jumps.
ROW = '''
typedef unsigned char u8;
typedef unsigned short u16;
typedef short s16;
typedef void (*fn)(void);
typedef u8 (*coll_fn)(void *, int, int, int);
typedef u8 (*ledge_fn)(int, int, int);
typedef u8 (*at_fn)(int, int);
void entry(void) {
    u8 *ob = (u8 *)(SYM_gObjectEvents + 0x24 * *(volatile u8 *)(SYM_gPlayerAvatar + 5));
    volatile u8 *out = (volatile u8 *)RESULTS;
    s16 x0 = *(s16 *)(ob + 0x10), y0 = *(s16 *)(ob + 0x12);
    u8 e0 = ob[0x0B], b0 = ob[0x1E], f0 = ob[1];
    ob[1] &= ~0x80;                                  /* not tracked by the camera */
    for (int i = 0; i < WIDTH; i++) {
        s16 x = X0 + i, y = Y;
        *(s16 *)(ob + 0x10) = x;
        *(s16 *)(ob + 0x12) = y;
        ob[0x0B] = (ob[0x0B] & 0xF0) | (((at_fn)(SYM_MapGridGetElevationAt | 1))(x, y) & 0x0F);
        ob[0x1E] = ((at_fn)(SYM_MapGridGetMetatileBehaviorAt | 1))(x, y);
        for (int d = 1; d <= 4; d++) {
            int tx = x + (d == 4) - (d == 3), ty = y + (d == 1) - (d == 2);
            u8 r = ((coll_fn)(SYM_GetCollisionAtCoords | 1))(ob, tx, ty, d);
            if (((ledge_fn)(SYM_GetLedgeJumpDirection | 1))(tx, ty, d))
                r |= 0x80;
            out[4 * i + d - 1] = r;
        }
    }
    *(s16 *)(ob + 0x10) = x0;
    *(s16 *)(ob + 0x12) = y0;
    ob[0x0B] = e0;
    ob[0x1E] = b0;
    ob[1] = f0;
    out[4 * WIDTH] = 0xA5;                           /* done */
    *(volatile unsigned *)(SYM_gMain + 4) = SYM_CB2_Overworld | 1;
}
'''

GAME = {W.OK: 0, W.WALL: 2, W.OUTSIDE: 2, W.DIRECTION: 2, W.ELEVATION: 3}
COLLISION_OBJECT_EVENT = 4
MAPGRID_UNDEFINED = 0x3FF

fails = 0


def check(what, ok, detail=None):
    global fails
    print('  %s  %s%s' % ('ok  ' if ok else 'FAIL', what, (' (%s)' % (detail,)) if detail and not ok else ''))
    fails += 0 if ok else 1


def warp(m, g, mp):
    g.c.w32(E.FREE_EWRAM + 0x800, 0)
    g.c.call_once(WARP, defines={'MAP_GROUP': mp.group, 'MAP_NUM': mp.num,
                                 'X': mp.width // 2, 'Y': mp.height // 2})
    for _ in range(400):
        m.run(1)
        OS.keep_quiet([g])
    return g.player()[:2]


def compare_buffer(world, mp, c):
    base = c.sym['gBackupMapLayout']
    w, h, grid = struct.unpack('<iiI', c.read(base, 12))
    raw = struct.unpack('<%dH' % (w * h), c.read(grid, 2 * w * h))
    same = differ = off = 0
    first = None
    for y in range(h):
        for x in range(w):
            at = world.locate(mp, x, y)
            if at is None:
                # InitMapLayoutData fills the buffer with MAPGRID_UNDEFINED
                # and copies in the map and its connections.
                if raw[x + w * y] == MAPGRID_UNDEFINED:
                    off += 1
                else:
                    differ += 1
                    first = first or (x, y, 'off every map', hex(raw[x + w * y]))
                continue
            tm, tx, ty = at
            want = tm.blocks[(tx - W.MAP_OFFSET) + tm.width * (ty - W.MAP_OFFSET)]
            if raw[x + w * y] == want:
                same += 1
            else:
                differ += 1
                first = first or (x, y, tm.name, hex(raw[x + w * y]), hex(want))
    return (w, h), same, differ, off, first


def compare_steps(world, mp, m, g):
    c = g.c
    agree = disagree = objects = 0
    first = None
    by = {}
    x0 = W.MAP_OFFSET
    if 4 * mp.width + 1 > 0x600:
        raise ValueError('%s is too wide for the results buffer' % mp)
    for y in range(W.MAP_OFFSET, mp.height + W.MAP_OFFSET):
        c.w8(RESULTS + 4 * mp.width, 0)
        c.call_once(ROW, defines={'X0': x0, 'Y': y, 'WIDTH': mp.width, 'RESULTS': hex(RESULTS)})
        for _ in range(60):                  # a wide row takes a few frames
            m.run(1)
            if c.r8(RESULTS + 4 * mp.width) == 0xA5:
                break
        if c.r8(RESULTS + 4 * mp.width) != 0xA5:
            cb = c.callback2()
            raise RuntimeError('the row at y=%d did not run: callback2 %s (0x%08x), player %r'
                               % (y, c.name_of(cb & ~1), cb, g.player()))
        res = c.read(RESULTS, 4 * mp.width)
        for i in range(mp.width):
            x = x0 + i
            _c, z, _b = mp.tile(x, y)
            for d in (1, 2, 3, 4):
                r = res[4 * i + d - 1]
                coll, ledge = r & 0x7F, bool(r & 0x80)
                if coll == COLLISION_OBJECT_EVENT:
                    objects += 1
                    continue
                why, _ = world.check_step(mp, x, y, z, d)
                ok = (ledge if why == W.LEDGE else (not ledge and GAME[why] == coll))
                by[why] = by.get(why, 0) + 1
                if ok:
                    agree += 1
                else:
                    disagree += 1
                    first = first or (x, y, d, why, coll, ledge)
    return agree, disagree, objects, first, by


def main(rom, out, maps=MAPS):
    os.makedirs(out, exist_ok=True)
    print('the server\'s map reader against the game')
    world = W.World(rom)
    states, _ = L4.make_states(rom, out)
    m = E.Multi(rom, 1)
    m.core(0).load_state(states[0])
    g = OS.Game(m, 0)
    m.run(10)
    for name in maps:
        mp = world.by_name(name)
        where = warp(m, g, mp)
        check('%s: the game is there (%d.%d)' % (mp, where[0], where[1]), where == mp.key())
        layout = g.c.r32(g.c.sym['gMapHeader'])
        want = world.u32(world.u32(world.u32(world.sym['gMapGroups'] + 4 * mp.group) + 4 * mp.num))
        check('%s: the same layout (0x%08x)' % (name, layout), layout == want, '0x%08x' % want)
        size, same, differ, off, first = compare_buffer(world, mp, g.c)
        check('%s: the game\'s map buffer, %dx%d: %d tiles as the reader says, %d undefined past every edge'
              % (name, size[0], size[1], same, off), differ == 0 and same >= mp.width * mp.height,
              '%d differ, first %r' % (differ, first))
        agree, disagree, objects, first, by = compare_steps(world, mp, m, g)
        check('%s: %d steps judged as the game judges them %s (%d with an object event in the way)'
              % (name, agree, dict(sorted(by.items())), objects),
              disagree == 0 and agree > 2 * mp.width * mp.height,
              '%d disagree, first (x, y, dir, ours, game, ledge) %r' % (disagree, first))
    print('world_check: %s' % ('all ok' if not fails else '%d FAILED' % fails))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1], sys.argv[2], tuple(sys.argv[3:]) or MAPS))
