/* test_peer_lock.c -- the wireless cable's peer: locking, lapsing, strangers,
 * replacement, reclaiming entries; and the same under threads, with a mutex
 * standing in for the port's critical section (src/peer_lock.h). */
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include "peer_lock.h"

static int g_fail;
static void check(const char *what, int ok) { if (!ok) { printf("  FAIL  %s\n", what); g_fail++; } }

static const uint8_t A[6] = {1, 2, 3, 4, 5, 6}, B[6] = {9, 9, 9, 9, 9, 9}, C[6] = {7, 7, 7, 7, 7, 7};
#define T 3000000LL                                 /* a 3 s timeout */

/* ---- under threads: an rx thread and a cable thread, as on the board ----
 * The peer table is modelled as the set of boards with an entry (boards are
 * 1..50, a MAC of six equal bytes), changed only under the mutex, as the
 * port's add and delete follow what the module hands over. */
static peer_lock_t g_p;
static pthread_mutex_t g_mu = PTHREAD_MUTEX_INITIALIZER;
static int g_stop, g_torn, g_max_entries, g_sweeps;
static unsigned char g_table[64];

static int table_size(void) { int n = 0; for (int k = 0; k < 64; k++) n += g_table[k]; return n; }

static void *rx_thread(void *arg) {
    (void)arg;
    int64_t now = 0;
    for (int i = 0; i < 400000; i++) {
        uint8_t src[6];
        memset(src, (i / 1000) % 50 + 1, 6);        /* 50 boards, each for a while */
        now += (i % 1000 == 999) ? 4 * T : 100;    /* then quiet long enough to lapse */
        pthread_mutex_lock(&g_mu);
        if (peer_lock_rx(&g_p, src, now) && peer_lock_accept(&g_p, src, now)) g_table[src[0]] = 1;   /* add_peer */
        pthread_mutex_unlock(&g_mu);
    }
    __atomic_store_n(&g_stop, 1, __ATOMIC_SEQ_CST);
    return NULL;
}

static void collect(void) {                         /* the cable thread's part, under the mutex */
    uint8_t d[6], s[6];
    const int locked = peer_lock_dest(&g_p, d);
    if (locked) for (int k = 1; k < 6; k++) g_torn |= d[k] != d[0];   /* a MAC from two boards */
    while (peer_lock_take_stale(&g_p, s)) g_table[s[0]] = 0;          /* esp_now_del_peer */
    if (peer_lock_take_overflow(&g_p)) {                              /* the sweep */
        g_sweeps++;
        for (int k = 0; k < 64; k++) if (!(locked && k == d[0])) g_table[k] = 0;
    }
    if (table_size() > g_max_entries) g_max_entries = table_size();
}

static void *cable_thread(void *arg) {
    (void)arg;
    while (!__atomic_load_n(&g_stop, __ATOMIC_SEQ_CST)) {
        pthread_mutex_lock(&g_mu);
        collect();
        pthread_mutex_unlock(&g_mu);
    }
    return NULL;
}

int main(void) {
    peer_lock_t p;
    uint8_t d[6], s[6];
    peer_lock_init(&p, T);
    check("unlocked: broadcast", !peer_lock_dest(&p, d));
    check("unlocked: any board's datagram passes", peer_lock_rx(&p, A, 100));
    check("the session accepts A: locked (the port adds A's entry)", peer_lock_accept(&p, A, 100));
    check("... sending to A", peer_lock_dest(&p, d) && !memcmp(d, A, 6));
    check("a stranger B is dropped while A is locked", !peer_lock_rx(&p, B, 200));
    check("... and cannot take the lock", !peer_lock_accept(&p, B, 200) && peer_lock_dest(&p, d) && !memcmp(d, A, 6));
    check("A again passes", peer_lock_rx(&p, A, T));
    check("nothing stale yet", !peer_lock_take_stale(&p, s));
    check("A quiet past the timeout: B's datagram passes (the lock lapsed)", peer_lock_rx(&p, B, 2 * T + 1));
    check("... A's entry is stale, handed over once to delete", peer_lock_take_stale(&p, s) && !memcmp(s, A, 6) &&
          !peer_lock_take_stale(&p, s));
    check("B locks", peer_lock_accept(&p, B, 2 * T + 2) && peer_lock_dest(&p, d) && !memcmp(d, B, 6));
    peer_lock_release(&p);
    check("a release (start, stop): broadcast again, B's entry stale", !peer_lock_dest(&p, d) &&
          peer_lock_take_stale(&p, s) && !memcmp(s, B, 6));
    peer_lock_accept(&p, C, 10 * T);
    peer_lock_release(&p);
    peer_lock_accept(&p, C, 10 * T + 1);
    check("released and locked to the same board again: its entry is kept (in use)", !peer_lock_take_stale(&p, s));
    peer_lock_init(&p, T);
    const int64_t big = (int64_t)1 << 40;          /* past 32 bits of microseconds (71 minutes) */
    peer_lock_accept(&p, A, big);
    check("times past 2^32 us: no lapse within the timeout", peer_lock_rx(&p, A, big + T - 1) && peer_lock_dest(&p, d));
    check("... and a lapse past it", peer_lock_rx(&p, B, big + 3 * T) && !peer_lock_dest(&p, d));

    /* threads: 50 boards come and go 400 times; the MAC is never torn, and the
     * entries added minus those deleted never run past one live plus one stale */
    peer_lock_init(&g_p, T);
    pthread_t a, b;
    pthread_create(&a, NULL, rx_thread, NULL);
    pthread_create(&b, NULL, cable_thread, NULL);
    pthread_join(a, NULL);
    pthread_join(b, NULL);
    pthread_mutex_lock(&g_mu);
    collect();
    uint8_t live[6];
    const int locked_end = peer_lock_dest(&g_p, live);
    const int left = table_size(), only_locked = !left || (left == 1 && locked_end && g_table[live[0]]);
    pthread_mutex_unlock(&g_mu);
    char msg[160];
    check("threads: a locked MAC is never half one board, half another", !g_torn);
    snprintf(msg, sizeof msg, "threads: every entry reclaimed: %d left, the locked board's only (at most %d at once; %d sweeps)",
             left, g_max_entries, g_sweeps);
    check(msg, only_locked && g_max_entries <= PEER_LOCK_STALE + 2);

    /* the ring by itself: nine lapses with no one collecting */
    peer_lock_init(&p, T);
    for (int k = 0; k < 9; k++) {
        uint8_t m[6];
        memset(m, k + 1, 6);
        peer_lock_accept(&p, m, k * 10 * T);
        peer_lock_release(&p);
    }
    int got = 0;
    while (peer_lock_take_stale(&p, s)) got++;
    snprintf(msg, sizeof msg, "nine stale entries, a ring of eight: eight handed over (%d), and a sweep asked for", got);
    check(msg, got == 8 && peer_lock_take_overflow(&p) && !peer_lock_take_overflow(&p));
    printf("%s\n", g_fail ? "FAILED" : "peer_lock: all checks passed");
    return g_fail != 0;
}
