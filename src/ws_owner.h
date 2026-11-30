/* ws_owner.h -- which WebSocket owns /gblink, portable so the host tests it
 * (test/test_ws_owner.c; port/esp32s3/net_esp32s3.c uses it).
 *
 * The newest host wins: a connection replaces the one before. A close, or a
 * connection that ends, releases /gblink only if it is still the owner -- a
 * replaced host closing late must not cut off the host that replaced it. */
#ifndef WS_OWNER_H
#define WS_OWNER_H

#define WS_NO_OWNER (-1)

static inline int ws_owner_connect(int owner, int fd) { (void)owner; return fd; }
static inline int ws_owner_close(int owner, int fd) { return fd == owner ? WS_NO_OWNER : owner; }

/* The same, on the shared owner itself, in one atomic step: the web server's
 * task (a close) and the link's (a failed send) both release, and a host may
 * connect between a read of the owner and a write of it. Returns whether fd
 * was the owner, and is no longer. */
static inline int ws_owner_release(volatile int *owner, int fd) {
    int expect = fd;
    return fd != WS_NO_OWNER &&
           __atomic_compare_exchange_n(owner, &expect, WS_NO_OWNER, 0, __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST);
}
static inline void ws_owner_take(volatile int *owner, int fd) { __atomic_store_n(owner, fd, __ATOMIC_SEQ_CST); }

#endif
