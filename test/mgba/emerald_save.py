"""emerald_save.py -- a save to continue from, made by the game itself, for
the tests that boot Emerald from the start (test/mgba/novaboot_entry.py).

    import emerald_save as ES
    data = ES.continue_save(rom, out_dir)      # 128 KB, cached in out_dir

A new game (union_room.new_game) to the overworld in the player's house,
a Pokemon in the party (the game's ScriptGiveMon: a Torchic, level 5, so a
battle can start; FLAG_SYS_POKEMON_GET set, so the start menu offers the
party), then the game's own save (TrySavingData(SAVE_NORMAL)). The
result is checked: the newest save slot's 14 sectors carry the game's
signature. Cached by the ROM's SHA-1, never committed: it is made from the
user's ROM.
"""
import hashlib
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import emerald as E        # noqa: E402
import union_room as U     # noqa: E402

SPECIES_TORCHIC = 280      # pokeemerald include/constants/species.h
FLAG_SYS_POKEMON_GET = 0x860   # include/constants/flags.h: the start menu shows POKeMON
VERSION = 2                # in the cache's name: a change here makes a new save
SAVE_NORMAL = 0
SECTOR = 0x1000
SIGNATURE = 0x08012025     # SECTOR_SIGNATURE, include/save.h

GIVE_AND_SAVE = '''
typedef void (*fn)(void);
typedef unsigned char (*give_fn)(unsigned short, unsigned char, unsigned short, unsigned, unsigned, unsigned char);
typedef unsigned char (*save_fn)(unsigned char);
typedef void (*flag_fn)(unsigned short);
void entry(void) {
    ((give_fn)(SYM_ScriptGiveMon | 1))(SPECIES, 5, 0, 0, 0, 0);
    ((flag_fn)(SYM_FlagSet | 1))(FLAG_GET);
    *(volatile unsigned *)DONE = ((save_fn)(SYM_TrySavingData | 1))(SAVE_NORMAL) | 0x100;
    *(volatile unsigned *)(SYM_gMain + 4) = SYM_CB2_Overworld | 1;
}
'''


def sectors_ok(data):
    """How many 4 KB sectors carry the game's signature (a good save has 14
    in its newest slot, 28 once both slots were written)."""
    return sum(1 for i in range(len(data) // SECTOR)
               if struct.unpack_from('<I', data, i * SECTOR + 0xFF8)[0] == SIGNATURE)


def continue_save(rom, out):
    os.makedirs(out, exist_ok=True)
    sha = hashlib.sha1(open(rom, 'rb').read()).hexdigest()[:12]
    path = os.path.join(out, 'emerald-continue-%s-v%d.sav' % (sha, VERSION))
    if os.path.exists(path):
        return open(path, 'rb').read()
    e = E.Emu(rom)
    e.run(60)
    U.new_game(e)
    done = E.FREE_EWRAM + 0x7F0
    e.w32(done, 0)
    e.call_once(GIVE_AND_SAVE, defines={'SPECIES': SPECIES_TORCHIC, 'SAVE_NORMAL': SAVE_NORMAL,
                                        'DONE': hex(done), 'FLAG_GET': hex(FLAG_SYS_POKEMON_GET)})
    for _ in range(600):
        e.run(1)
        if e.r32(done):
            break
    result = e.r32(done)
    if result != 0x101:                       # SAVE_STATUS_OK is 1
        raise RuntimeError('the game did not save (TrySavingData said %#x)' % result)
    e.run(30)
    data = e.savedata()
    if sectors_ok(data) < 14:
        raise RuntimeError('the save has %d good sectors, not 14' % sectors_ok(data))
    open(path, 'wb').write(data)
    return data


if __name__ == '__main__':
    d = continue_save(sys.argv[1], sys.argv[2])
    print('emerald_save: %d bytes, %d good sectors' % (len(d), sectors_ok(d)))
