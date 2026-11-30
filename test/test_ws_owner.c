/* test_ws_owner.c -- /gblink's owner through connections and closes, in the
 * orders hosts make them (src/ws_owner.h). */
#include <stdio.h>
#include "ws_owner.h"

static int g_fail;
static void check(const char *what, int ok) {
    if (!ok) { printf("  FAIL  %s\n", what); g_fail++; }
}

int main(void) {
    int o = WS_NO_OWNER;
    o = ws_owner_connect(o, 7);
    check("host A (fd 7) connects: it owns /gblink", o == 7);
    o = ws_owner_connect(o, 9);
    check("host B (fd 9) connects: B replaces A", o == 9);
    o = ws_owner_close(o, 7);
    check("A closes late: B still owns /gblink (the audit's stale close)", o == 9);
    o = ws_owner_close(o, 9);
    check("B closes: nobody owns it", o == WS_NO_OWNER);
    o = ws_owner_close(o, 9);
    check("a second close of B changes nothing", o == WS_NO_OWNER);
    o = ws_owner_connect(o, 7);
    check("a descriptor reused by a new host (A's 7 again) owns it", o == 7);
    o = ws_owner_close(o, 12);
    check("a close from a socket that never owned it changes nothing", o == 7);
    /* the shared, atomic forms the port uses */
    volatile int owner = WS_NO_OWNER;
    ws_owner_take(&owner, 7);
    ws_owner_take(&owner, 9);
    check("release by a replaced host (7) fails, B (9) keeps it", !ws_owner_release(&owner, 7) && owner == 9);
    check("release by the owner (9) succeeds", ws_owner_release(&owner, 9) && owner == WS_NO_OWNER);
    check("releasing 'no owner' is refused", !ws_owner_release(&owner, WS_NO_OWNER) && owner == WS_NO_OWNER);
    /* a send fails on A's descriptor after B has connected: B stays */
    ws_owner_take(&owner, 7);
    const int sending = owner;          /* the link task read A */
    ws_owner_take(&owner, 9);           /* B connects meanwhile */
    check("a failed send on A after B connected leaves B", !ws_owner_release(&owner, sending) && owner == 9);
    printf("%s\n", g_fail ? "FAILED" : "ws_owner: all checks passed");
    return g_fail != 0;
}
