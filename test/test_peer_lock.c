/* peer_lock.h: the wireless cable's choice of peer, and the peer table it leaves. */
#include <stdio.h>
#include <string.h>

#include "peer_lock.h"

static int fails;
static void check(const char *what, int ok) {
    printf("  %s  %s\n", ok ? "ok  " : "FAIL", what);
    fails += !ok;
}

#define TIMEOUT 3000000              /* us */

/* ESP-NOW's peer table, as the port drives it: a fixed number of entries */
#define TABLE 20
static uint8_t table[TABLE][6];
static int     used;
static int find(const uint8_t m[6]) {
    for (int i = 0; i < used; i++) if (!memcmp(table[i], m, 6)) return i;
    return -1;
}
static int add(const uint8_t m[6]) {
    if (find(m) >= 0) return 1;
    if (used == TABLE) return 0;           /* ESP_ERR_ESPNOW_FULL */
    memcpy(table[used++], m, 6);
    return 1;
}
static void del(const uint8_t m[6]) {
    int i = find(m);
    if (i >= 0) memmove(table[i], table[i + 1], (size_t)(--used - i) * 6);
}

/* gblink_peer_radio_accepted(), as the port does it */
static int accepted(peer_lock_t *p, const uint8_t src[6], int64_t now) {
    uint8_t stale[6];
    if (!peer_lock_accepted(p, src, now)) return 0;
    if (peer_lock_reclaim(p, src, stale)) del(stale);
    if (!add(src)) return 0;
    return peer_lock_take(p, src, now);
}

static void mac(uint8_t m[6], int n) {
    const uint8_t b[6] = { 0x24, 0x6f, 0x28, 0, (uint8_t)(n >> 8), (uint8_t)n };
    memcpy(m, b, 6);
}

int main(void) {
    peer_lock_t p;
    uint8_t a[6], b[6], c[6], to[6];
    mac(a, 1); mac(b, 2); mac(c, 3);

    printf("peer_lock: finding the peer\n");
    peer_lock_init(&p);
    check("unlocked: sends broadcast", !peer_lock_target(&p, to));
    check("unlocked: any sender is passed on", peer_lock_rx(&p, a, 100, TIMEOUT));
    check("A accepted: locked to A", accepted(&p, a, 100) && peer_lock_target(&p, to) && !memcmp(to, a, 6));
    check("locked: B is dropped", !peer_lock_rx(&p, b, 200, TIMEOUT));
    check("locked: A is passed on", peer_lock_rx(&p, a, 300, TIMEOUT));
    check("locked: accepting B again changes nothing", !accepted(&p, b, 400) && !memcmp(p.mac, a, 6));

    printf("peer_lock: letting go\n");
    check("A silent past the timeout: B is passed on", peer_lock_rx(&p, b, 300 + TIMEOUT + 1, TIMEOUT));
    check("... and A is stale, to be deleted", p.stale && !memcmp(p.stale_mac, a, 6) && !p.locked);
    check("B accepted: A deleted from the table, B in it, locked to B",
          accepted(&p, b, 300 + TIMEOUT + 2) && find(a) < 0 && find(b) >= 0 && !memcmp(p.mac, b, 6));
    check("the table holds one unicast peer", used == 1);

    printf("peer_lock: the same peer back after its timeout\n");
    check("B silent, then B again", peer_lock_rx(&p, b, 10 * TIMEOUT, TIMEOUT) && !p.locked && p.stale);
    check("B relocked without deleting its own entry", accepted(&p, b, 10 * TIMEOUT) && find(b) >= 0 && used == 1);

    printf("peer_lock: a restart\n");
    peer_lock_release(&p);
    uint8_t stale[6];
    check("releases B, stale", !p.locked && p.stale);
    check("reclaim with nothing to keep gives B", peer_lock_reclaim(&p, NULL, stale) && !memcmp(stale, b, 6));
    del(stale);
    check("table empty", used == 0);

    printf("peer_lock: another board took the cable meanwhile\n");
    peer_lock_init(&p);
    check("A accepted, then C locks before A is taken",
          peer_lock_accepted(&p, a, 1) && peer_lock_take(&p, c, 1) && !peer_lock_take(&p, a, 2) &&
          !memcmp(p.mac, c, 6));

    printf("peer_lock: pairing many boards in turn\n");
    peer_lock_init(&p);
    used = 0;
    int64_t t = 0;
    int ok = 1;
    for (int n = 10; n < 60; n++) {                 /* 50 boards, more than the table */
        uint8_t m[6];
        mac(m, n);
        t += TIMEOUT + 1;                            /* the last one went quiet */
        ok &= peer_lock_rx(&p, m, t, TIMEOUT);
        ok &= accepted(&p, m, t);
        ok &= used == 1 && find(m) >= 0;
    }
    check("50 boards paired one after another: each locks, the table never fills", ok);

    printf(fails ? "FAILED\n" : "all checks passed\n");
    return fails != 0;
}
