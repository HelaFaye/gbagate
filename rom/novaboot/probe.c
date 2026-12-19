/*
 * probe.c -- the probe payload's C (probe.S has its entry and layout).
 *
 * From the IRQ: count, and keep our hook on the game's main-loop callback
 * (gMain.callback1), which the game rewrites at every change of scene: put
 * back each time it is lost, chaining whatever the game set
 * (gen3-poke-multiplayer's EnsureCallback1Hook, payload/main.c, a6248f3;
 * rewritten). Only while the game is in the overworld (gMain.callback2 is
 * CB2_Overworld), as theirs: a battle saves gMain.callback1 when it starts
 * and puts it back when it ends. Saved, it is our hook; refreshed during the
 * battle, the hook would chain the battle's own callback1, and after the
 * battle keep running it on the field (found by novaboot_entry.py: the
 * return to the field stopped at CB2_ReturnToField). Refreshed only in the
 * overworld, what it chains is the overworld's when the battle restores it.
 * From the main loop (nb_cb1, before the game's callback1):
 * count, then run the game's. That is where the agent's work on object
 * events will go: never from the IRQ.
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

void nb_cb1(void) {
    nb_counts.cb1_runs++;
    nb_agent_frame();
    uint32_t orig = s_orig_cb1;
    if (orig) {
        ((callback_t)orig)();
    }
}

extern void nb_agent_frame(void);

void nb_irq(void) {
    nb_counts.irqs++;
    if (REG_IF & REG_IE & 1) {
        nb_counts.vblanks++;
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
