"""mmo_agent.py -- the in-game agent of the shared overworld, speaking the
board's link words (src/mmo_link.h), for the tests that run Emerald through
the emulated adapter.

The agent is a game Task, as overworld_sync.py's stand-in is (the game's own
RunTasks calls it every frame). Each frame it:
  - decodes the words the board sent (MMO_SPAWN, MMO_MOVE, MMO_REMOVE) into
    its mailbox, dropping a spawn meant for another map;
  - runs the mailbox with the game's own functions, in order for each
    figure: a figure still walking holds back its own later commands, the
    others' go on; a walk with another of the same figure's walks waiting
    behind it plays at run speed, so a figure that fell behind catches up
    (doc/MMO.md, Netcode) (SpawnSpecialObjectEventParameterized,
    ObjectEventSetHeldMovement, RemoveObjectEvent);
  - empties the mailbox when its player changes map (the game has dropped
    every figure);
  - says MMO_STATE when its player, its count of commands or its free slots
    change, once the one before has gone out: only the newest matters, and
    a stale count holds the board's commands back.

Its words go over the GBA's own serial port: the agent is a Multi-Play
child (slot 1) on the board's cable, the board its parent (slot 0), which
clocks every transfer. Its serial interrupt handler, serial() below, takes
the board's word from SIOMULTI0 into the RX ring and puts the agent's next
word (or IDLE) in SIOMLT_SEND for the transfer after; the task does the
rest at frame time.

Sharing the port with the game's link code: Emerald sets its own
SerialCB as the serial callback at boot and leaves it there, parking its
link by turning the serial interrupt off (DisableSerial). So the port is
the game's while its cable link is open (sLinkOpen) or it runs the wireless
adapter (gWirelessCommType); otherwise the agent claims it: Multi-Play,
115200 bd, the interrupt on, serial() as the callback. If the game opens
its link, serial() hands the callback back to SerialCB on the first
interrupt and passes that interrupt on, and the task does not claim the
port again until the game has closed its link.

Layout, in the 4 KB of free EWRAM (emerald.FREE_EWRAM):
  +0x100 the agent's code       +0xA00 RX ring: head, tail, 128 words
  +0xB10 the mailbox: a count, then 16 commands of 6 words (one a figure)
  +0xD80 TX ring: head, tail, 32 words (the task writes, serial() sends)
  +0xF48 the frame decoder      +0xF70 counters and what was last said
  +0xF90 a place: pending, map, x, y, facing

MMO_PLACE (a step the server refused: the tile was another player's) is
kept outside the mailbox, the newest one only; once the player stands still
(the game's own test: gPlayerAvatar.tileTransitionState is not
T_TILE_TRANSITION) on that map, the agent puts the player there
(MovePlayerToMapCoords) and moves the camera and the map with it
(MoveCameraAndRedrawMap). A place for another map is dropped.
"""
import emerald as E

AGENT = E.FREE_EWRAM + 0x100
AGENT_MAX = 0x700
MAILBOX = E.FREE_EWRAM + 0xB10
NMB = 16                      # mailbox slots: one for each figure the game can hold
TXRING = E.FREE_EWRAM + 0xD80
RXRING = E.FREE_EWRAM + 0xA00
DECODER = E.FREE_EWRAM + 0xF48
COUNTS = E.FREE_EWRAM + 0xF70
PLACE = E.FREE_EWRAM + 0xF90
RING = 32                     # TX ring, words
RXN = 128                     # RX ring, words: ~20 frames at six a frame
IDLE = 0x0000

# COUNTS: received, overflow, bad, last map, said once, the 6 words said,
# then RX words dropped (ring full), the port is ours, transfers seen, places
# acted on, and the task's runs (one a game frame: the game's own speed)
C_RECEIVED, C_OVERFLOW, C_BAD, C_MAP, C_SAID = 0, 1, 2, 3, 4
C_RXDROP, C_OWN, C_XFERS, C_PLACED, C_RUNS = 11, 12, 13, 14, 15

SRC = r'''
typedef unsigned char u8;
typedef unsigned short u16;
typedef short s16;
typedef void (*fn)(void);
typedef u8 (*spawn_fn)(u8, u8, u8, s16, s16, u8);
typedef u8 (*id_fn)(u8, u8, u8);
typedef u8 (*u8obj_fn)(void *);
typedef u8 (*set_fn)(void *, u8);
typedef void (*rm_fn)(void *);
#define MB ((volatile u16 *)MAILBOX)
#define TX ((volatile u16 *)TXRING)
#define RX ((volatile u16 *)RXRING)
#define D  ((volatile u16 *)DECODER)       /* have, n, type, sum, w[15] */
#define C  ((volatile u16 *)COUNTS)        /* received, overflow, bad, map, said, said[6] */
#define P  ((volatile u16 *)PLACE)         /* pending, map, x, y, facing */
typedef void (*mv_fn)(s16, s16);
typedef void (*cam_fn)(int, int);
#define NMB 16
#define RXN 128
#define REG16(a) (*(volatile u16 *)(a))
#define SIOMULTI0   REG16(0x04000120)
#define SIOCNT      REG16(0x04000128)
#define SIOMLT_SEND REG16(0x0400012A)
#define RCNT        REG16(0x04000134)
#define INTR_SERIAL 0x80
#define SERIAL_CB   (*(volatile unsigned *)(SYM_gMain + 0x18))   /* gMain.serialCallback */
typedef void (*intr_fn)(u16);

void entry(u8 task);
static void serial(void);
static int game_has_port(void) {
    return *(volatile u8 *)SYM_sLinkOpen || *(volatile u8 *)SYM_gWirelessCommType;
}

static void tx(u16 w) {
    u16 t = TX[1];
    TX[2 + (t & 31)] = w;
    TX[1] = (u16)(t + 1);
}


/* A frame of the board's, whole: into the mailbox, as the stand-in's commands. */
static void command(u16 type, u16 group, u16 num) {
    C[0] = (u16)((C[0] + 1) & 0x7FFF);
    int n = MB[0];
    if (n >= NMB) { C[1]++; return; }
    volatile u16 *c = MB + 1 + 6 * n;
    if (type == 3) {                                  /* MMO_SPAWN */
        if (D[4 + 5] != (u16)(group << 8 | num)) return;   /* for another map */
        c[0] = 1; c[1] = D[4]; c[2] = D[5]; c[3] = D[6]; c[4] = D[7]; c[5] = D[8];
    } else if (type == 4) {                           /* MMO_MOVE */
        c[0] = 2; c[1] = D[4]; c[2] = D[5]; c[3] = c[4] = c[5] = 0;
    } else if (type == 5) {                           /* MMO_REMOVE */
        c[0] = 3; c[1] = D[4]; c[2] = c[3] = c[4] = c[5] = 0;
    } else {
        return;
    }
    MB[0] = (u16)(n + 1);
}

/* One word from the board (src/mmo_link.c, the same rules). */
static void hear(u16 w, u16 group, u16 num) {
    if (D[0] == 0) {
        if (w == 0 || w == 0xFFFF) return;
        if ((w & 0xFF00) != 0xA500 || (w & 0xF0) == 0) { C[2]++; return; }
        D[2] = (w >> 4) & 15; D[1] = w & 15; D[3] = (u16)(0x5A5A + w); D[0] = 1;
        return;
    }
    if (w == 0xFFFF) { C[2]++; D[0] = 0; return; }
    if (D[0] <= D[1]) {
        D[4 + D[0] - 1] = w; D[3] = (u16)(D[3] + w); D[0]++;
        return;
    }
    D[0] = 0;
    u16 sum = D[3] == 0xFFFF ? 0xFFFE : D[3];
    if (w != sum) {
        C[2]++;
        if ((w & 0xFF00) == 0xA500 && (w & 0xF0)) hear(w, group, num);
        return;
    }
    if (D[2] == 6) {                                  /* MMO_PLACE: the newest only */
        if (D[1] == 4) { P[1] = D[4]; P[2] = D[5]; P[3] = D[6]; P[4] = D[7]; P[0] = 1; }
        return;
    }
    command(D[2], group, num);
}

void entry(u8 task) {
    (void)task;
    const u8 *sb = *(u8 **)SYM_gSaveBlock1Ptr;
    const u8 group = sb[4], num = sb[5];
    const u16 map = (u16)(group << 8 | num);
    C[15]++;                               /* a game frame */

    /* The port: the game's while its link is open, else ours. */
    if (game_has_port()) {
        if (SERIAL_CB == (unsigned)serial) SERIAL_CB = SYM_SerialCB | 1;
        C[12] = 0;
    } else if (SERIAL_CB != (unsigned)serial || (SIOCNT & 0x7000) != 0x6000 || (RCNT & 0x8000)) {
        ((intr_fn)(SYM_DisableInterrupts | 1))(INTR_SERIAL);
        RCNT = 0;
        SIOCNT = 0x2000;                   /* Multi-Play */
        SIOCNT = 0x2000 | 0x4000 | 3;      /* its interrupt, 115200 bd (the parent's sets the pace) */
        SIOMLT_SEND = 0;
        SERIAL_CB = (unsigned)serial;
        ((intr_fn)(SYM_EnableInterrupts | 1))(INTR_SERIAL);
        C[12] = 1;
    }

    if (C[3] != map) {                     /* a new map: the game dropped every figure */
        C[3] = map;
        MB[0] = 0;
        D[0] = 0;
    }

    while (RX[0] != RX[1]) {               /* the board's words */
        u16 h = RX[0];
        hear(RX[2 + (h & (RXN - 1))], group, num);
        RX[0] = (u16)(h + 1);
    }

    /* The mailbox, in order for each figure: a figure still walking holds
     * back its own later commands, not the other figures'. */
    int n = MB[0], kept = 0;
    unsigned held = 0;                      /* figures (lid & 31) waiting this frame */
    for (int k = 0; k < n; k++) {
        volatile u16 *c = MB + 1 + 6 * k;
        const u8 lid = (u8)c[1];
        const unsigned bit = 1u << (lid & 31);
        int keep = (held & bit) != 0;
        if (!keep) {
            const u8 id = ((id_fn)(SYM_GetObjectEventIdByLocalIdAndMap | 1))(lid, num, group);
            u8 *obj = (u8 *)SYM_gObjectEvents + 0x24 * id;
            if (c[0] == 1) {
                if (id == 16)
                    ((spawn_fn)(SYM_SpawnSpecialObjectEventParameterized | 1))((u8)c[2], 0, lid, (s16)c[3], (s16)c[4], (u8)c[5]);
            } else if (c[0] == 2) {
                if (id != 16) {
                    if (((u8obj_fn)(SYM_ObjectEventClearHeldMovementIfFinished | 1))(obj) == 0) {
                        keep = 1;           /* still walking */
                    } else {
                        /* Catching up: another walk of this figure's waiting
                         * behind this one, so this one at run speed
                         * (WALK_NORMAL_* 0x08-0x0B -> WALK_FAST_* 0x15-0x18). */
                        u8 act = (u8)c[2];
                        if (act >= 0x08 && act <= 0x0B)
                            for (int j = k + 1; j < n; j++) {
                                volatile u16 *d = MB + 1 + 6 * j;
                                if (d[0] == 2 && d[1] == lid && d[2] >= 0x08 && d[2] <= 0x0B) {
                                    act = (u8)(act - 0x08 + 0x15);
                                    break;
                                }
                            }
                        ((set_fn)(SYM_ObjectEventSetHeldMovement | 1))(obj, act);
                    }
                }
            } else if (c[0] == 3) {
                if (id != 16) ((rm_fn)(SYM_RemoveObjectEvent | 1))(obj);
            }
        }
        if (keep) {
            held |= bit;
            if (kept != k)
                for (int w = 0; w < 6; w++) MB[1 + 6 * kept + w] = c[w];
            kept++;
        }
    }
    MB[0] = (u16)kept;

    /* MMO_STATE, when anything in it changed. */
    const u8 *pa = (const u8 *)SYM_gPlayerAvatar;
    const u8 *ob = (const u8 *)SYM_gObjectEvents + 0x24 * pa[5];

    /* A place from the server: our player back where it has us. */
    if (P[0] && P[1] != map) {
        P[0] = 0;
    } else if (P[0] && pa[3] != 1) {           /* standing still (not T_TILE_TRANSITION) */
        const s16 x = (s16)P[2], y = (s16)P[3];
        const int dx = x - *(const s16 *)(ob + 0x10), dy = y - *(const s16 *)(ob + 0x12);
        P[0] = 0;
        if (dx || dy) {
            ((mv_fn)(SYM_MovePlayerToMapCoords | 1))(x, y);
            ((cam_fn)(SYM_MoveCameraAndRedrawMap | 1))(dx, dy);
        }
        C[14]++;
    }
    u16 s[6];
    s[0] = map;
    s[1] = *(const u16 *)(ob + 0x10);
    s[2] = *(const u16 *)(ob + 0x12);
    s[3] = (u16)((ob[0x18] & 15) | (ob[0x0B] & 15) << 4 | (pa[7] & 1) << 8);
    s[4] = C[0];
    s[5] = (u16)(NMB - MB[0]);
    int same = C[4] != 0;
    for (int i = 0; i < 6; i++) same = same && C[5 + i] == s[i];
    if (!same && TX[0] == TX[1]) {         /* the last one sent: only the newest matters */
        u16 hdr = 0xA500 | 1 << 4 | 6, sum = (u16)(0x5A5A + hdr);
        tx(hdr);
        for (int i = 0; i < 6; i++) { tx(s[i]); sum = (u16)(sum + s[i]); C[5 + i] = s[i]; }
        tx(sum == 0xFFFF ? 0xFFFE : sum);
        C[4] = 1;
    }
}

/* The serial interrupt (gMain.serialCallback, from the game's SerialIntr):
 * a transfer is done. The board's word into the RX ring, ours for the next
 * transfer into SIOMLT_SEND. */
static void serial(void) {
    if (game_has_port()) {                 /* the game opened its link: give it back */
        SERIAL_CB = SYM_SerialCB | 1;
        C[12] = 0;
        ((fn)(SYM_SerialCB | 1))();
        return;
    }
    const u16 w = SIOMULTI0;
    const u16 t = RX[1];
    if ((u16)(t - RX[0]) < RXN) {
        RX[2 + (t & (RXN - 1))] = w;
        RX[1] = (u16)(t + 1);
    } else {
        C[11]++;
    }
    u16 out = IDLE, h = TX[0];
    if (h != TX[1]) {
        out = TX[2 + (h & 31)];
        TX[0] = (u16)(h + 1);
    }
    SIOMLT_SEND = out;
    C[13]++;
}

'''


def build(sym):
    code = E.build_thumb(SRC, AGENT, sym, {'MAILBOX': hex(MAILBOX), 'TXRING': hex(TXRING),
                                           'RXRING': hex(RXRING), 'DECODER': hex(DECODER),
                                           'COUNTS': hex(COUNTS), 'IDLE': hex(IDLE),
                                           'PLACE': hex(PLACE)})
    assert len(code) <= AGENT_MAX, 'the agent outgrew its room (%d bytes)' % len(code)
    return code


def install(core, code):
    """The agent's code, and its rings and counters cleared."""
    core.write(AGENT, code)
    core.write(MAILBOX, bytes(2 + 12 * NMB))
    core.write(TXRING, bytes(4 + 2 * RING))
    core.write(RXRING, bytes(4 + 2 * RXN))
    core.write(DECODER, bytes(0x28))
    core.write(COUNTS, bytes(0x20))
    core.write(PLACE, bytes(10))


def counts(core):
    return {'received': core.r16(COUNTS), 'overflow': core.r16(COUNTS + 2), 'bad': core.r16(COUNTS + 4),
            'rx_dropped': core.r16(COUNTS + 2 * C_RXDROP), 'own_port': core.r16(COUNTS + 2 * C_OWN),
            'transfers': core.r16(COUNTS + 2 * C_XFERS), 'placed': core.r16(COUNTS + 2 * C_PLACED),
            'runs': core.r16(COUNTS + 2 * C_RUNS)}
