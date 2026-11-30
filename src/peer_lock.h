/* peer_lock.h -- the wireless cable's choice of peer: which board it is locked
 * to, when that lock lapses, and which unicast peer entry is left to delete.
 * Portable, so the host tests it (test/test_peer_lock.c).
 *
 * Not thread-safe by itself: port/esp32s3/peer_espnow_esp32s3.c holds one
 * critical section around every call, so the MAC, the flag and the 64-bit
 * time always change together. Nothing here blocks or calls ESP-NOW: the port
 * adds and deletes peer entries outside the critical section, as
 * peer_lock_take_stale() hands them over.
 */
#ifndef PEER_LOCK_H
#define PEER_LOCK_H
#include <stdbool.h>
#include <stdint.h>

#define PEER_LOCK_STALE 8

typedef struct {
    bool     locked;
    uint8_t  mac[6];
    int64_t  last_rx_us;
    /* released peers' entries, still to delete: a ring, as several may lapse
     * before the cable's thread comes for them */
    uint8_t  stale_mac[PEER_LOCK_STALE][6];
    uint8_t  stale_head, stale_count;
    bool     stale_overflow;  /* the ring was full: sweep the whole table */
    int64_t  timeout_us;
} peer_lock_t;

void peer_lock_init(peer_lock_t *p, int64_t timeout_us);
/* Let go of the peer (start, stop); its entry becomes stale. */
void peer_lock_release(peer_lock_t *p);
/* A datagram from src at now: whether to pass it on. A lock that went quiet
 * for timeout_us lapses here first (the peer's entry becomes stale). */
bool peer_lock_rx(peer_lock_t *p, const uint8_t src[6], int64_t now);
/* The session accepted a datagram from src: lock to it if not locked.
 * Returns true when this call made the lock (the port then adds src's entry). */
bool peer_lock_accept(peer_lock_t *p, const uint8_t src[6], int64_t now);
/* Where to send: the locked peer's MAC into out, or false (broadcast). */
bool peer_lock_dest(const peer_lock_t *p, uint8_t out[6]);
/* A stale entry to delete, each once: true with its MAC in out. One that is
 * the locked peer again is not handed over (still in use). */
bool peer_lock_take_stale(peer_lock_t *p, uint8_t out[6]);
/* Whether the ring overflowed since the last call (and clears it): then
 * entries were lost from it, and the port deletes every unicast entry but the
 * locked peer's (esp_now_fetch_peer). */
bool peer_lock_take_overflow(peer_lock_t *p);
#endif
