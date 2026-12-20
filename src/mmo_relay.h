/*
 * mmo_relay.h -- the board's part of the shared overworld (doc/MMO.md).
 *
 * Between the in-game agent (link words, mmo_link.h) and the server
 * (messages, mmo_net.h):
 *
 *   - the agent's MMO_STATE becomes MN_STATE to the server, when it changes;
 *   - the server's MN_PLAYER and MN_GONE become the agent's commands, as the
 *     overworld test's server stand-in made them: a figure is spawned when a
 *     player arrives on this map (then turned their way), walked one step at
 *     a time, turned in place, placed again after a stall or a warp, and
 *     removed when they leave;
 *   - commands go to the agent no faster than its mailbox has room for: its
 *     MMO_STATE says how many it has received and how many slots are free;
 *   - the server's MN_PLACE (a step of ours it refused: the tile was another
 *     player's) becomes MMO_PLACE, ahead of the queue and outside the
 *     credits; only the newest one is kept.
 *
 *   - a figure with MMO_FOLD commands already queued takes no more: the
 *     server's further updates for it are folded into the newest (after a
 *     stall the server's steps arrive in a burst, and only where each
 *     player is now matters). Once its commands have gone, it catches up
 *     from where its figure will be: one tile, a walk; two in a straight
 *     line, two walks; anything else, placed. Nor is anything pushed into
 *     a full queue: a figure without room for its next commands (a spawn,
 *     a removal, a place) waits the same way, so after a stall no command
 *     is lost and nothing has to be placed again for it.
 *
 * When this board's own player changes map, the game has dropped every
 * figure: queued commands for the old map are discarded and players on the
 * new map are spawned afresh. A frame already being sent is finished through
 * its checksum before idle or a new-map command; its credit is retained.
 * This preserves the wire decoder's frame boundary while the agent filters
 * stale spawns by map and clears its mailbox on the map transition. A command
 * queue that overflows (an agent that stopped taking them)
 * marks the players it lost a step for, and they are placed again once
 * there is room.
 *
 * Not thread-safe: the firmware calls it from the link task and its network
 * task under one lock.
 */

#ifndef MMO_RELAY_H
#define MMO_RELAY_H

#include <stdbool.h>
#include <stdint.h>

#include "mmo_link.h"
#include "mmo_net.h"

#ifdef __cplusplus
extern "C" {
#endif

#define MMO_LOCALID     0x40     /* remote player p is the figure with local id 0x40 + p */
#define MMO_GFX_BRENDAN 0        /* OBJ_EVENT_GFX_BRENDAN_NORMAL */
#define MMO_GFX_MAY     89       /* OBJ_EVENT_GFX_MAY_NORMAL     */
#define MMO_QUEUE       32
#define MMO_FOLD        2        /* commands one figure may have queued; past that, folded */

typedef void (*mmo_send_fn)(void *ctx, const mn_msg_t *m);

typedef struct {
    bool        known;           /* the server has told us where they are */
    mmo_state_t st;
    bool        shown;           /* a figure is up (or on its way)         */
    mmo_state_t shown_st;        /* where that figure is going to be       */
    bool        resync;          /* lost a step to a full queue            */
    uint8_t     queued;          /* its commands in the queue, not yet sent */
    bool        behind;          /* waiting (folded, or no room): catch up later */
} mmo_peer_t;

typedef struct {
    mmo_send_fn send;
    void       *ctx;

    bool        have_me;
    mmo_state_t me;
    int         pid;             /* ours, -1 until MN_WELCOME */

    mmo_peer_t  peer[MMO_MAX_PLAYERS];

    mmo_msg_t   q[MMO_QUEUE];    /* commands for the agent, in order */
    uint8_t     qpeer[MMO_QUEUE];/* whose figure each is for         */
    int         qh, qn;

    uint16_t    out[MMO_MAX_WORDS + 2];
    int         out_n, out_i;    /* the frame going out, word by word */

    mmo_rx_t    rx;
    uint16_t    sent;            /* commands sent, mod 0x8000         */
    uint16_t    acked;           /* the agent's count of them         */
    uint8_t     free;            /* its mailbox slots free, last said */
    bool        agent_seen;

    bool        place_pending;   /* an MN_PLACE not yet sent on       */
    mmo_state_t place;

    uint32_t    words, states, commands, overflows, places;
    uint32_t    folded;          /* server updates not shown at once: folded into a newer one */
    int         max_queued;      /* the queue's high-water mark      */
} mmo_relay_t;

/* Says MN_HELLO through send. */
void mmo_relay_init(mmo_relay_t *r, mmo_send_fn send, void *ctx);

/* One link transfer: the word the agent sent, and the word to answer with. */
uint16_t mmo_relay_word(mmo_relay_t *r, uint16_t from_game);

/* A message from the server. */
void mmo_relay_net(mmo_relay_t *r, const mn_msg_t *m);

/* Commands queued and not yet sent: for the screen and the tests. */
int mmo_relay_pending(const mmo_relay_t *r);

#ifdef __cplusplus
}
#endif

#endif /* MMO_RELAY_H */
