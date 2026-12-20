/*
 * agent.c -- the native Emerald MMO agent inside NovaBoot's resident payload.
 *
 * Ported from test/mgba/mmo_agent.py's C agent (the emulator's former
 * injected Task), keeping its wire protocol and game API calls. Here the
 * same state machine is linked into the NovaBoot payload and run from the
 * callback1 hook installed by probe.c. The serial callback remains the
 * game's interrupt-side entry point; the callback1 work drains its RX ring,
 * updates object events and stages MMO_STATE for the next transfer.
 *
 * GBA symbols come from pret/pokeemerald's symbols branch via gen_syms.py.
 * No game bytes are embedded: only the addresses of public symbols are used.
 */

#include <stdint.h>

#include "nb_syms.h"

typedef uint8_t  u8;
typedef uint16_t u16;
typedef int16_t  s16;
typedef uint32_t u32;

typedef void (*fn_t)(void);
typedef u8 (*spawn_fn)(u8, u8, u8, s16, s16, u8);
typedef u8 (*id_fn)(u8, u8, u8);
typedef u8 (*object_fn)(void *);
typedef u8 (*set_fn)(void *, u8);
typedef void (*remove_fn)(void *);
typedef void (*move_fn)(s16, s16);
typedef void (*camera_fn)(int, int);
typedef void (*interrupt_fn)(u16);

#define REG16(a) (*(volatile u16 *)(uintptr_t)(a))
#define SIOMULTI0   REG16(0x04000120)
#define SIOCNT      REG16(0x04000128)
#define SIOMLT_SEND REG16(0x0400012A)
#define RCNT        REG16(0x04000134)
#define INTR_SERIAL 0x0080u
#define SERIAL_CB   (*(volatile u32 *)(uintptr_t)(NB_GMAIN + 0x18))

#define MMO_IDLE      0x0000u
#define MMO_HDR       0xA500u
#define MMO_CHECK     0x5A5Au
#define MMO_MAX_WORDS 15
#define MMO_STATE     1u
#define MMO_PLACE     6u
#define MMO_SPAWN     3u
#define MMO_MOVE      4u
#define MMO_REMOVE    5u

#define MAILBOX_SLOTS 16u
#define RX_SLOTS      128u
#define TX_SLOTS      32u

typedef struct {
    u16 op, lid, a, b, c, d;
} mailbox_item_t;

typedef struct {
    volatile u16 head, tail;
    volatile u16 word[RX_SLOTS];
} rx_ring_t;

typedef struct {
    volatile u16 head, tail;
    volatile u16 word[TX_SLOTS];
} tx_ring_t;

typedef struct {
    u16 have, n, type, sum;
    u16 word[MMO_MAX_WORDS];
} decoder_t;

typedef struct {
    volatile u16 pending, map, x, y, facing;
} place_t;

typedef struct {
    u32 frames;
    u32 commands;
    u32 mailbox_overflow;
    u32 bad_frames;
    u32 rx_dropped;
    u32 port_owned;
    u32 transfers;
    u32 places;
    u32 mailbox_used;
    u32 tx_words;
    /* Decoder diagnostics; appended so the original ten stats stay ABI-stable. */
    u32 bad_header;
    u32 bad_early_idle;
    u32 bad_checksum;
    u32 last_bad_reason;
    u32 last_bad_word;
    u32 last_bad_have;
    u32 last_bad_n;
    u32 last_bad_type;
    u32 last_bad_sum;
    u32 last_bad_expected;
    u32 last_bad_frame;
} nb_agent_stats_t;

/* Exported for the mGBA regression; it lives inside the copied payload. */
volatile nb_agent_stats_t nb_agent_stats;

static volatile mailbox_item_t s_mailbox[MAILBOX_SLOTS];
static volatile u16 s_mailbox_count;
static rx_ring_t s_rx;
static tx_ring_t s_tx;
static decoder_t s_decoder;
static place_t s_place;
static volatile u16 s_mailbox_map;
static volatile u16 s_last_state[6];
static volatile u16 s_have_last_state;

enum {
    NB_BAD_FRAME_HEADER = 1,
    NB_BAD_FRAME_EARLY_IDLE,
    NB_BAD_FRAME_CHECKSUM,
};

static void note_bad_frame(u32 reason, u16 word, u16 expected)
{
    decoder_t *d = &s_decoder;
    nb_agent_stats.bad_frames++;
    if (reason == NB_BAD_FRAME_HEADER) {
        nb_agent_stats.bad_header++;
    } else if (reason == NB_BAD_FRAME_EARLY_IDLE) {
        nb_agent_stats.bad_early_idle++;
    } else if (reason == NB_BAD_FRAME_CHECKSUM) {
        nb_agent_stats.bad_checksum++;
    }
    nb_agent_stats.last_bad_reason = reason;
    nb_agent_stats.last_bad_word = word;
    nb_agent_stats.last_bad_have = d->have;
    nb_agent_stats.last_bad_n = d->n;
    nb_agent_stats.last_bad_type = d->type;
    nb_agent_stats.last_bad_sum = d->sum;
    nb_agent_stats.last_bad_expected = expected;
    nb_agent_stats.last_bad_frame = nb_agent_stats.frames;
}

static int game_has_port(void)
{
    return *(volatile u8 *)(uintptr_t)NB_S_LINK_OPEN != 0 ||
           *(volatile u8 *)(uintptr_t)NB_G_WIRELESS_COMM_TYPE != 0;
}

static void tx_word(u16 word)
{
    const u16 tail = s_tx.tail;
    if ((u16)(tail - s_tx.head) >= TX_SLOTS) {
        return;
    }
    s_tx.word[tail & (TX_SLOTS - 1u)] = word;
    s_tx.tail = (u16)(tail + 1u);
    nb_agent_stats.tx_words++;
}

/* Queue one complete MMO frame; its checksum and framing match src/mmo_link.c. */
static void tx_state(const u16 state[6])
{
    const u16 header = (u16)(MMO_HDR | (MMO_STATE << 4) | 6u);
    u16 sum = (u16)(MMO_CHECK + header);
    tx_word(header);
    for (u16 i = 0; i < 6; i++) {
        tx_word(state[i]);
        sum = (u16)(sum + state[i]);
        s_last_state[i] = state[i];
    }
    tx_word(sum == 0xFFFFu ? 0xFFFEu : sum);
    s_have_last_state = 1;
}

/*
 * Interrupt-side callback. The GBA's SerialIntr calls gMain.serialCallback.
 * Keep it short: capture the board's word into RX and stage the next TX word.
 */
void nb_serial_callback(void)
{
    if (game_has_port()) {
        SERIAL_CB = NB_SERIAL_CB | 1u;
        nb_agent_stats.port_owned = 0;
        ((fn_t)(uintptr_t)(NB_SERIAL_CB | 1u))();
        return;
    }

    const u16 word = SIOMULTI0;
    const u16 tail = s_rx.tail;
    if ((u16)(tail - s_rx.head) < RX_SLOTS) {
        s_rx.word[tail & (RX_SLOTS - 1u)] = word;
        s_rx.tail = (u16)(tail + 1u);
    } else {
        nb_agent_stats.rx_dropped++;
    }

    u16 out = MMO_IDLE;
    const u16 head = s_tx.head;
    if (head != s_tx.tail) {
        out = s_tx.word[head & (TX_SLOTS - 1u)];
        s_tx.head = (u16)(head + 1u);
    }
    SIOMLT_SEND = out;
    nb_agent_stats.transfers++;
}

/* A completed frame from the board becomes one mailbox operation. */
static void queue_command(u16 type, u16 group, u16 num)
{
    const u16 count = s_mailbox_count;
    nb_agent_stats.commands++;
    if (count >= MAILBOX_SLOTS) {
        nb_agent_stats.mailbox_overflow++;
        return;
    }

    volatile mailbox_item_t *item = &s_mailbox[count];
    if (type == MMO_SPAWN) {
        if (s_decoder.word[5] != (u16)((group << 8) | num)) {
            return;                         /* another map */
        }
        item->op = 1;
        item->lid = s_decoder.word[0];
        item->a = s_decoder.word[1];
        item->b = s_decoder.word[2];
        item->c = s_decoder.word[3];
        item->d = s_decoder.word[4];
    } else if (type == MMO_MOVE) {
        item->op = 2;
        item->lid = s_decoder.word[0];
        item->a = s_decoder.word[1];
        item->b = item->c = item->d = 0;
    } else if (type == MMO_REMOVE) {
        item->op = 3;
        item->lid = s_decoder.word[0];
        item->a = item->b = item->c = item->d = 0;
    } else {
        return;
    }
    s_mailbox_count = (u16)(count + 1u);
}

/* Decode one word of the board's MMO wire protocol. */
static void hear_word(u16 word, u16 group, u16 num)
{
    decoder_t *d = &s_decoder;
    if (d->have == 0) {
        if (word == MMO_IDLE || word == 0xFFFFu) {
            return;
        }
        if ((word & 0xFF00u) != MMO_HDR || (word & 0x00F0u) == 0) {
            note_bad_frame(NB_BAD_FRAME_HEADER, word, 0);
            return;
        }
        d->type = (u16)((word >> 4) & 0x0Fu);
        d->n = (u16)(word & 0x0Fu);
        d->sum = (u16)(MMO_CHECK + word);
        d->have = 1;
        return;
    }

    if (word == 0xFFFFu) {
        note_bad_frame(NB_BAD_FRAME_EARLY_IDLE, word, 0);
        d->have = 0;
        return;
    }
    if (d->have <= d->n) {
        d->word[d->have - 1u] = word;
        d->sum = (u16)(d->sum + word);
        d->have++;
        return;
    }

    const u16 expected = d->sum == 0xFFFFu ? 0xFFFEu : d->sum;
    if (word != expected) {
        note_bad_frame(NB_BAD_FRAME_CHECKSUM, word, expected);
        d->have = 0;
        if ((word & 0xFF00u) == MMO_HDR && (word & 0x00F0u) != 0) {
            hear_word(word, group, num);     /* it may be the next header */
        }
        return;
    }
    d->have = 0;

    if (d->type == MMO_PLACE) {
        if (d->n == 4u) {
            s_place.map = d->word[0];
            s_place.x = d->word[1];
            s_place.y = d->word[2];
            s_place.facing = d->word[3];
            s_place.pending = 1;
        }
        return;
    }
    queue_command(d->type, group, num);
}

/*
 * Called once from callback1 per overworld frame. The game keeps its own
 * SerialCB while a cable link or Wireless Adapter session is active.
 */
void nb_agent_frame(void)
{
    const u32 save_block = *(volatile u32 *)(uintptr_t)NB_GSAVE_BLOCK1_PTR;
    const u8 *sb = (const u8 *)(uintptr_t)save_block;
    const u8 group = sb[4], num = sb[5];
    const u16 map = (u16)(((u16)group << 8) | num);
    nb_agent_stats.frames++;

    if (game_has_port()) {
        if (SERIAL_CB == (u32)(uintptr_t)nb_serial_callback) {
            SERIAL_CB = NB_SERIAL_CB | 1u;
        }
        nb_agent_stats.port_owned = 0;
    } else if (SERIAL_CB != (u32)(uintptr_t)nb_serial_callback ||
               (SIOCNT & 0x7000u) != 0x6000u || (RCNT & 0x8000u) != 0) {
        ((interrupt_fn)(uintptr_t)(NB_DISABLE_INTERRUPTS | 1u))(INTR_SERIAL);
        RCNT = 0;
        SIOCNT = 0x2000u;                         /* Multi-Play */
        SIOCNT = 0x2000u | 0x4000u | 3u;          /* IRQ, 115200 baud */
        SIOMLT_SEND = MMO_IDLE;
        SERIAL_CB = (u32)(uintptr_t)nb_serial_callback;
        ((interrupt_fn)(uintptr_t)(NB_ENABLE_INTERRUPTS | 1u))(INTR_SERIAL);
        nb_agent_stats.port_owned = 1;
    }

    if (s_mailbox_map != map) {
        s_mailbox_map = map;
        s_mailbox_count = 0;
        s_decoder.have = 0;
    }

    while (s_rx.head != s_rx.tail) {
        const u16 head = s_rx.head;
        hear_word(s_rx.word[head & (RX_SLOTS - 1u)], group, num);
        s_rx.head = (u16)(head + 1u);
    }

    /* Preserve order per figure; other figures continue while one walks. */
    const u16 count = s_mailbox_count;
    u16 kept = 0;
    u32 held = 0;
    for (u16 k = 0; k < count; k++) {
        volatile mailbox_item_t *item = &s_mailbox[k];
        const u8 lid = (u8)item->lid;
        const u32 bit = 1u << (lid & 31u);
        int keep = (held & bit) != 0;
        if (!keep) {
            const u8 id = ((id_fn)(uintptr_t)(NB_GET_OBJECT_EVENT_ID_BY_LOCAL_ID_AND_MAP | 1u))(lid, num, group);
            u8 *object = (u8 *)(uintptr_t)NB_GOBJECT_EVENTS + 0x24u * id;
            if (item->op == 1u) {
                if (id == 16u) {
                    ((spawn_fn)(uintptr_t)(NB_SPAWN_SPECIAL_OBJECT_EVENT_PARAMETERIZED | 1u))(
                        (u8)item->a, 0, lid, (s16)item->b, (s16)item->c, (u8)item->d);
                }
            } else if (item->op == 2u) {
                if (id != 16u) {
                    if (((object_fn)(uintptr_t)(NB_OBJECT_EVENT_CLEAR_HELD_MOVEMENT_IF_FINISHED | 1u))(object) == 0) {
                        keep = 1;
                    } else {
                        u8 action = (u8)item->a;
                        if (action >= 0x08u && action <= 0x0Bu) {
                            for (u16 j = (u16)(k + 1u); j < count; j++) {
                                volatile mailbox_item_t *next = &s_mailbox[j];
                                if (next->op == 2u && next->lid == lid &&
                                    next->a >= 0x08u && next->a <= 0x0Bu) {
                                    action = (u8)(action - 0x08u + 0x15u);
                                    break;
                                }
                            }
                        }
                        ((set_fn)(uintptr_t)(NB_OBJECT_EVENT_SET_HELD_MOVEMENT | 1u))(object, action);
                    }
                }
            } else if (item->op == 3u) {
                if (id != 16u) {
                    ((remove_fn)(uintptr_t)(NB_REMOVE_OBJECT_EVENT | 1u))(object);
                }
            }
        }

        if (keep) {
            held |= bit;
            if (kept != k) {
                volatile mailbox_item_t *dst = &s_mailbox[kept];
                dst->op = item->op;
                dst->lid = item->lid;
                dst->a = item->a;
                dst->b = item->b;
                dst->c = item->c;
                dst->d = item->d;
            }
            kept++;
        }
    }
    s_mailbox_count = kept;
    nb_agent_stats.mailbox_used = kept;

    const u8 *avatar = (const u8 *)(uintptr_t)NB_GPLAYER_AVATAR;
    const u8 *object = (const u8 *)(uintptr_t)NB_GOBJECT_EVENTS + 0x24u * avatar[5];

    /* A refused movement is applied once the GBA has stopped moving. */
    if (s_place.pending && s_place.map != map) {
        s_place.pending = 0;
    } else if (s_place.pending && avatar[3] != 1u) {
        const s16 x = (s16)s_place.x, y = (s16)s_place.y;
        const int dx = x - *(const s16 *)(object + 0x10);
        const int dy = y - *(const s16 *)(object + 0x12);
        s_place.pending = 0;
        if (dx || dy) {
            ((move_fn)(uintptr_t)(NB_MOVE_PLAYER_TO_MAP_COORDS | 1u))(x, y);
            ((camera_fn)(uintptr_t)(NB_MOVE_CAMERA_AND_REDRAW_MAP | 1u))(dx, dy);
        }
        nb_agent_stats.places++;
    }

    /* Only the newest state matters; don't queue another while one is in flight. */
    u16 state[6];
    state[0] = map;
    state[1] = *(const u16 *)(object + 0x10);
    state[2] = *(const u16 *)(object + 0x12);
    state[3] = (u16)((object[0x18] & 15u) |
                     ((object[0x0B] & 15u) << 4) |
                     ((avatar[7] & 1u) << 8));
    state[4] = (u16)(nb_agent_stats.commands & 0x7FFFu);
    state[5] = (u16)(MAILBOX_SLOTS - kept);

    int same = s_have_last_state != 0;
    for (u16 i = 0; i < 6; i++) {
        same = same && s_last_state[i] == state[i];
    }
    if (!same && s_tx.head == s_tx.tail) {
        tx_state(state);
    }
}
