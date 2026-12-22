/*
 * probe.c -- NovaBoot's resident hook and callback dispatcher (probe.S has
 * the payload entry and layout).
 *
 * The IRQ hook counts interrupts and, only while the game is in the
 * overworld, keeps gMain.callback1 pointed at nb_cb1. Emerald rewrites that
 * callback when changing scenes; during a battle it saves and restores the
 * overworld callback, so refreshing the hook outside the overworld would
 * accidentally chain the battle callback after returning to the field.
 *
 * nb_cb1 runs the resident MMO agent once per overworld frame, then chains
 * the game's current callback1. The serial interrupt path remains separate
 * in agent.c: it only captures the board's word and stages the next reply.
 */
#include <stdint.h>

#include "nb_syms.h"

#define REG_IE  (*(volatile uint16_t *)0x04000200)
#define REG_IF  (*(volatile uint16_t *)0x04000202)
#define CALLBACK1 (*(volatile uint32_t *)NB_GMAIN)        /* gMain.callback1 */
#define CALLBACK2 (*(volatile uint32_t *)(NB_GMAIN + 4))  /* gMain.callback2 */

typedef struct {
    uint32_t irqs, vblanks, cb1_runs, cb1_installs, cb1_orig;
} nb_counts_t;
extern volatile nb_counts_t nb_counts;

typedef void (*callback_t)(void);
static volatile uint32_t s_orig_cb1;

extern void nb_agent_frame(void);
extern void nb_a_guard(void);
extern void nb_save_guard(void);

void nb_cb1(void) {
    nb_counts.cb1_runs++;
    nb_agent_frame();
    nb_a_guard();                                      /* before the game's callback1 reads A (guards.c) */
    uint32_t orig = s_orig_cb1;
    if (orig) {
        ((callback_t)orig)();
    }
}

void nb_irq(void) {
    nb_counts.irqs++;
    if (REG_IF & REG_IE & 1) {
        nb_counts.vblanks++;
        nb_save_guard();                               /* each frame, wherever the game is (guards.c) */
    }
    if (CALLBACK2 != (NB_CB2_OVERWORLD | 1)) {
        return;                                        /* not in the overworld: leave it be */
    }
    uint32_t mine = (uint32_t)(uintptr_t)&nb_cb1;     /* Thumb: bit 0 set */
    uint32_t cur = CALLBACK1;
    if (cur != mine) {
        s_orig_cb1 = cur;
        nb_counts.cb1_orig = cur;
        CALLBACK1 = mine;
        nb_counts.cb1_installs++;
    }
}
