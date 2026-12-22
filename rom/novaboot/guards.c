/*
 * guards.c -- what keeps the figures from reaching the game's script engine
 * and its save (doc/MMO.md, "Combining with gen3-poke-multiplayer", step 2).
 *
 * After gen3-poke-multiplayer's payload/main.c (Wired-Ariel, commit
 * a6248f3b696d2c38c15fe5dce226828ea3adde7f, GPL-3.0, as gbagate is):
 * FrontObjectClass and the callback1 trampoline that takes A away, and
 * ScrubSaveStaging. Rewritten here, the comments translated; the addresses
 * from pret's symbols (nb_syms.h).
 *
 * The A button. A figure is an object event with no template on the map
 * (SpawnSpecialObjectEventParameterized). Pressing A in front of it, the
 * game looks its script up by local id, finds no template, and still reads
 * the script pointer from where the template would be: from near address 0,
 * the BIOS. That is run as a script: they measured random dialogue and a
 * warp, and such a script can set flags and variables in the save. So in the
 * frame A is newly pressed, nb_a_guard() (from the main-loop hook, before the
 * game's callback1 reads the keys) repeats the game's own search for what
 * the player faces -- the first active object event on the tile in front at
 * a compatible elevation, else, across a counter, on the tile beyond -- and
 * if it is a figure (local id 0x40-0x4F, the board's) or any other object
 * event of this map without a template, takes A out of this frame's keys.
 *
 * The save. The game copies gObjectEvents into the save block
 * (gSaveBlock1Ptr->objectEvents) when it saves, and a continue loads them
 * back. nb_save_guard() (from the IRQ, every frame, wherever the game is:
 * saves start from the start menu, scripts and the Hall of Fame) clears any
 * figure in that copy exactly as the game's ClearObjectEvent clears a slot.
 * Their reasoning for why it is in time: the save writes SaveBlock2's sector
 * first, an erase and 4096 bytes programmed with polling, more than a frame
 * with interrupts on; the copy holding the object events (SaveBlock1 +0xA30)
 * is taken into the write buffer only afterwards. novaboot_native_adapter.py
 * checks the flash itself after a save with figures on screen.
 */
#include <stdint.h>

#include "nb_syms.h"

typedef uint8_t  u8;
typedef uint16_t u16;
typedef int16_t  s16;
typedef uint32_t u32;

#define FIGURE_LID_FIRST   0x40u          /* src/mmo_relay.h MMO_LOCALID: 0x40 + player */
#define FIGURE_LID_LAST    0x4Fu
#define OBJECT_EVENTS      16u
#define OBJECT_EVENT_SIZE  0x24u
#define SB1_OBJECT_EVENTS  0xA30u          /* pret include/global.h, struct SaveBlock1 */
#define LOCALID_PLAYER     0xFFu
#define A_BUTTON           0x0001u

#define GMAIN_NEW_KEYS_RAW       0x2Au      /* pret include/main.h, struct Main */
#define GMAIN_NEW_KEYS           0x2Eu
#define GMAIN_NEW_AND_REPEATED   0x30u

/* For the tests: in the payload, read through its symbol. */
typedef struct {
    u32 a_suppressed;      /* frames A was taken away in front of a figure */
    u32 a_front_figure;    /* ... of which the object faced was a figure */
    u32 save_scrubs;       /* figure entries cleared from the save block's copy */
} nb_guard_stats_t;
volatile nb_guard_stats_t nb_guard_stats;

typedef u8 (*behavior_fn)(int, int);

static int is_figure(u8 lid) {
    return lid >= FIGURE_LID_FIRST && lid <= FIGURE_LID_LAST;
}

void nb_save_guard(void) {
    u32 sb1 = *(volatile u32 *)(uintptr_t)NB_GSAVE_BLOCK1_PTR;
    if (sb1 < 0x02000000u || sb1 >= 0x02040000u) {
        return;                                   /* not set up yet */
    }
    for (u32 i = 0; i < OBJECT_EVENTS; i++) {
        volatile u8 *e = (volatile u8 *)(uintptr_t)(sb1 + SB1_OBJECT_EVENTS + OBJECT_EVENT_SIZE * i);
        if (!is_figure(e[8])) {
            continue;
        }
        /* ClearObjectEvent: all zero, then localId LOCALID_PLAYER, mapNum and
         * mapGroup MAP_UNDEFINED, movementActionId MOVEMENT_ACTION_NONE. */
        for (u32 k = 0; k < OBJECT_EVENT_SIZE; k++) {
            e[k] = 0;
        }
        e[8] = LOCALID_PLAYER;
        e[9] = 0xFF;
        e[10] = 0xFF;
        e[0x1C] = 0xFF;
        nb_guard_stats.save_scrubs++;
    }
}

/* Whether the current map's events have a template with this local id. */
static int has_template(u8 lid) {
    u32 events = *(volatile u32 *)(uintptr_t)(NB_GMAP_HEADER + 4);
    if (events < 0x02000000u) {
        return 0;
    }
    u8 count = *(volatile u8 *)(uintptr_t)events;
    u32 templates = *(volatile u32 *)(uintptr_t)(events + 4);
    if (!templates) {
        return 0;
    }
    for (u32 i = 0; i < count && i < 64u; i++) {
        if (*(volatile u8 *)(uintptr_t)(templates + 24u * i) == lid) {   /* ObjectEventTemplate.localId */
            return 1;
        }
    }
    return 0;
}

void nb_a_guard(void) {
    volatile u16 *new_keys = (volatile u16 *)(uintptr_t)(NB_GMAIN + GMAIN_NEW_KEYS);
    if (!(*new_keys & A_BUTTON)) {
        return;
    }
    u8 player_id = *(volatile u8 *)(uintptr_t)(NB_GPLAYER_AVATAR + 5);   /* objectEventId */
    if (player_id >= OBJECT_EVENTS) {
        return;
    }
    const volatile u8 *p = (const volatile u8 *)(uintptr_t)(NB_GOBJECT_EVENTS + OBJECT_EVENT_SIZE * player_id);
    u8 dir = p[0x18] & 0x0F;                      /* facingDirection */
    if (dir < 1 || dir > 4) {
        return;
    }
    static const s16 dx[5] = { 0, 0, 0, -1, 1 }, dy[5] = { 0, 1, -1, 0, 0 };
    s16 tx = (s16)(*(volatile s16 *)(p + 0x10) + dx[dir]);
    s16 ty = (s16)(*(volatile s16 *)(p + 0x12) + dy[dir]);
    u8 pz = p[0x0B] & 0x0F;                       /* currentElevation */
    u32 sb1 = *(volatile u32 *)(uintptr_t)NB_GSAVE_BLOCK1_PTR;

    const volatile u8 *found = 0;
    for (u32 hop = 0; hop < 2 && !found; hop++) {
        if (hop == 1) {                           /* nobody there: across a counter, as the game */
            if (((behavior_fn)(uintptr_t)(NB_MAPGRID_GET_METATILE_BEHAVIOR_AT | 1u))(tx, ty) != NB_MB_COUNTER) {
                return;
            }
            tx = (s16)(tx + dx[dir]);
            ty = (s16)(ty + dy[dir]);
        }
        for (u32 i = 0; i < OBJECT_EVENTS; i++) {
            const volatile u8 *o = (const volatile u8 *)(uintptr_t)(NB_GOBJECT_EVENTS + OBJECT_EVENT_SIZE * i);
            if (!(o[0] & 1) || *(volatile s16 *)(o + 0x10) != tx || *(volatile s16 *)(o + 0x12) != ty) {
                continue;
            }
            u8 oz = o[0x0B] & 0x0F;
            if (oz != 0 && pz != 0 && oz != pz) {
                continue;
            }
            if (o[8] != LOCALID_PLAYER) {         /* the game takes the first; the player is no one */
                found = o;
            }
            break;
        }
    }
    if (!found) {
        return;
    }
    u8 lid = found[8];
    int figure = is_figure(lid);
    if (!figure) {
        /* Another map's object (the strip of a connected map) has its own
         * template there; this map's object must have one here. */
        if (!sb1 || found[9] != *(volatile u8 *)(uintptr_t)(sb1 + 5) ||
            found[10] != *(volatile u8 *)(uintptr_t)(sb1 + 4) || has_template(lid)) {
            return;
        }
    }
    *new_keys &= (u16)~A_BUTTON;
    *(volatile u16 *)(uintptr_t)(NB_GMAIN + GMAIN_NEW_KEYS_RAW) &= (u16)~A_BUTTON;
    *(volatile u16 *)(uintptr_t)(NB_GMAIN + GMAIN_NEW_AND_REPEATED) &= (u16)~A_BUTTON;
    nb_guard_stats.a_suppressed++;
    if (figure) {
        nb_guard_stats.a_front_figure++;
    }
}
