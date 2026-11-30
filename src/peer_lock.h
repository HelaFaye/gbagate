/*
 * peer_lock.h -- the wireless link cable's choice of peer, as plain state.
 *
 * The cable broadcasts until gbl_peer accepts a sender, then locks to that MAC and
 * sends to it unicast. GBL_PEER_TIMEOUT_MS of silence (or a restart) lets it go, so
 * another board can be found. A released peer is remembered as stale until the
 * owner deletes it from the radio's peer table (on a thread that may call the
 * driver), so the table doesn't fill with every board ever paired.
 *
 * No locking here: the port holds one lock around every call (the receive callback
 * and the cable's thread both use it), and makes the radio calls -- adding the peer,
 * deleting the stale one, sending -- outside it, with what these return.
 */
#ifndef PEER_LOCK_H
#define PEER_LOCK_H

#include <stdbool.h>
#include <stdint.h>
#include <string.h>

typedef struct {
    bool     locked;
    uint8_t  mac[6];           /* the locked peer                                  */
    int64_t  last_rx_us;       /* its last datagram                                */
    bool     stale;            /* stale_mac was released and may still be in the   */
    uint8_t  stale_mac[6];     /* radio's peer table                               */
} peer_lock_t;

static inline void peer_lock_init(peer_lock_t *p) { memset(p, 0, sizeof *p); }

/* Let the locked peer go (a restart, or its timeout): it becomes stale */
static inline void peer_lock_release(peer_lock_t *p) {
    if (!p->locked) return;
    memcpy(p->stale_mac, p->mac, 6);
    p->stale = true;
    p->locked = false;
}

/* A datagram from src at now: true to pass it on to gbl_peer. A locked cable drops
 * other senders; a locked peer silent for longer than timeout_us is released first. */
static inline bool peer_lock_rx(peer_lock_t *p, const uint8_t src[6], int64_t now, int64_t timeout_us) {
    if (p->locked && now - p->last_rx_us > timeout_us) peer_lock_release(p);
    if (!p->locked) return true;
    if (memcmp(src, p->mac, 6) != 0) return false;
    p->last_rx_us = now;
    return true;
}

/* gbl_peer accepted a datagram from src. True if the cable should lock to it: the
 * owner adds src to the radio's peer table, then calls peer_lock_take(). */
static inline bool peer_lock_accepted(peer_lock_t *p, const uint8_t src[6], int64_t now) {
    if (p->locked) {
        if (memcmp(src, p->mac, 6) == 0) p->last_rx_us = now;
        return false;
    }
    return true;
}

/* The peer to delete from the radio's table before locking to src (none if it is
 * src itself: it stays): true and out filled, and it's no longer stale. */
static inline bool peer_lock_reclaim(peer_lock_t *p, const uint8_t keep[6], uint8_t out[6]) {
    if (!p->stale) return false;
    p->stale = false;
    if (keep && memcmp(keep, p->stale_mac, 6) == 0) return false;
    memcpy(out, p->stale_mac, 6);
    return true;
}

/* src is in the radio's table: lock to it, unless another took the cable meanwhile */
static inline bool peer_lock_take(peer_lock_t *p, const uint8_t src[6], int64_t now) {
    if (p->locked) return false;
    memcpy(p->mac, src, 6);
    p->last_rx_us = now;
    p->locked = true;
    return true;
}

/* Where to send: the locked peer (true, mac filled), else broadcast (false) */
static inline bool peer_lock_target(const peer_lock_t *p, uint8_t mac[6]) {
    if (!p->locked) return false;
    memcpy(mac, p->mac, 6);
    return true;
}

#endif
