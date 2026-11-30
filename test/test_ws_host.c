/* ws_host.h: the newest /gblink host wins, and only the active host's close counts. */
#include <stdio.h>

#include "ws_host.h"

static int fails;
static void check(const char *what, int ok) {
    printf("  %s  %s\n", ok ? "ok  " : "FAIL", what);
    fails += !ok;
}

int main(void) {
    printf("ws_host: one host, then a replacement\n");
    int host = -1;
    host = ws_host_connected(host, 7);                 /* A */
    check("A connects: A is the host", host == 7);
    host = ws_host_connected(host, 9);                 /* B replaces A */
    check("B connects: B is the host", host == 9);
    host = ws_host_closed(host, 7);                    /* A's close arrives late */
    check("A closes after it was replaced: B stays the host", host == 9);
    host = ws_host_closed(host, 9);
    check("B closes: no host", host == -1);
    host = ws_host_closed(host, 7);
    check("a close with no host leaves none", host == -1);
    printf(fails ? "FAILED\n" : "all checks passed\n");
    return fails != 0;
}
