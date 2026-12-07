/* peer_lock.c -- see peer_lock.h. */
#include "peer_lock.h"
#include <string.h>

void peer_lock_init(peer_lock_t *p, int64_t timeout_us) {
    memset(p, 0, sizeof *p);
    p->timeout_us = timeout_us;
}

void peer_lock_release(peer_lock_t *p) {
    if (!p->locked) return;
    p->locked = false;
    if (p->stale_count == PEER_LOCK_STALE) {
        p->stale_overflow = true;             /* the oldest is lost: a sweep finds it */
        p->stale_head = (uint8_t)((p->stale_head + 1) % PEER_LOCK_STALE);
        p->stale_count--;
    }
    memcpy(p->stale_mac[(p->stale_head + p->stale_count) % PEER_LOCK_STALE], p->mac, 6);
    p->stale_count++;
}

bool peer_lock_rx(peer_lock_t *p, const uint8_t src[6], int64_t now) {
    if (p->locked && now - p->last_rx_us > p->timeout_us) peer_lock_release(p);   /* went quiet */
    if (!p->locked) return true;
    if (memcmp(src, p->mac, 6) != 0) return false;          /* a stranger, while locked */
    p->last_rx_us = now;
    return true;
}

bool peer_lock_accept(peer_lock_t *p, const uint8_t src[6], int64_t now) {
    if (p->locked) {
        if (memcmp(src, p->mac, 6) == 0) p->last_rx_us = now;
        return false;
    }
    memcpy(p->mac, src, 6);
    p->last_rx_us = now;
    p->locked = true;
    return true;
}

bool peer_lock_dest(const peer_lock_t *p, uint8_t out[6]) {
    if (!p->locked) return false;
    memcpy(out, p->mac, 6);
    return true;
}

bool peer_lock_take_stale(peer_lock_t *p, uint8_t out[6]) {
    while (p->stale_count) {
        const uint8_t *m = p->stale_mac[p->stale_head];
        p->stale_head = (uint8_t)((p->stale_head + 1) % PEER_LOCK_STALE);
        p->stale_count--;
        if (p->locked && memcmp(m, p->mac, 6) == 0) continue;   /* relocked to it: in use */
        memcpy(out, m, 6);
        return true;
    }
    return false;
}

bool peer_lock_take_overflow(peer_lock_t *p) {
    const bool o = p->stale_overflow;
    p->stale_overflow = false;
    return o;
}
