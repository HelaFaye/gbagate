"""synthetic_world.py -- a made-up overworld with emerald_world's interface,
for the crowd test where there is no ROM (CI).

A grid of G x G maps, each W x H tiles (whole screens: 15 x 10), every map
connected to its neighbours on all four sides at offset 0, a share of each
map's tiles walls (fixed by the seed), the rest plain ground at elevation 3.
No warps, ledges, one-way edges or water: what this exercises is the
server's views, borders and load, not the game's rules, which
test/mgba/world_check.py holds to the game itself with the user's ROM.
"""
import random

import emerald_world as W

DIRECTIONS = {W.SOUTH: (0, 1), W.NORTH: (0, -1), W.WEST: (-1, 0), W.EAST: (1, 0)}


class SynthMap(W.Map):
    def __init__(self, group, num, name, width, height, walls):
        self.group, self.num, self.name = group, num, name
        self.width, self.height = width, height
        self.walls = walls                       # set of game coordinates
        self.connections, self.warps, self.objects = [], set(), set()
        self.mapsec = self.map_type = 0

    def tile(self, x, y):
        return (1 if (x, y) in self.walls else 0), 3, 0


class SynthWorld(W.World):
    def __init__(self, grid=8, width=45, height=30, wall=0.15, seed=1):
        rng = random.Random(seed)
        self.mb, self.mb_name, self.ground = {'MB_NORMAL': 0}, {0: 'MB_NORMAL'}, {0}
        self.into_blocked = {d: set() for d in DIRECTIONS}
        self.out_blocked = {d: set() for d in DIRECTIONS}
        self.ledge = {d: -1 for d in DIRECTIONS}
        self.group_sizes = [grid * grid]
        self.grid = grid
        self._maps = {}
        for r in range(grid):
            for c in range(grid):
                walls = {(x + W.MAP_OFFSET, y + W.MAP_OFFSET) for y in range(height) for x in range(width)
                         if rng.random() < wall}
                m = SynthMap(0, r * grid + c, 'M%d_%d' % (r, c), width, height, walls)
                self._maps[m.key()] = m
        for r in range(grid):
            for c in range(grid):
                m = self._maps[(0, r * grid + c)]
                for d, (dc, dr) in DIRECTIONS.items():
                    rr, cc = r + dr, c + dc
                    if 0 <= rr < grid and 0 <= cc < grid:
                        m.connections.append((d, 0, (0, rr * grid + cc)))

    def map(self, group, num=None):
        return self._maps.get(group if num is None else (group, num))
