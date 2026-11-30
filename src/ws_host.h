/*
 * ws_host.h -- which WebSocket is the /gblink host.
 *
 * One host at a time, and the newest wins: a second host replaces the first. So a
 * close counts only when it comes from the host that is active: the replaced one
 * closing later must not cut off the one that replaced it.
 *
 * -1: no host.
 */
#ifndef WS_HOST_H
#define WS_HOST_H

/* A host connected on fd: it's the host now */
static inline int ws_host_connected(int active, int fd) {
    (void)active;
    return fd;
}

/* The connection on fd closed: no host if it was the host, else as before */
static inline int ws_host_closed(int active, int fd) {
    return fd == active ? -1 : active;
}

#endif
