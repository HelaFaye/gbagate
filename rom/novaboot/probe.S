@ probe.S -- NovaBoot's resident payload entry (doc/MMO.md, "Combining with
@ gen3-poke-multiplayer"). The IRQ vector enters here; the handler uses its
@ own IWRAM-resident stack, calls the C hook, then tail-chains the game's IRQ
@ handler. probe.c runs the native MMO agent from the overworld callback1.
@
@ The entry is gen3-poke-multiplayer's (payload/hook.S, a6248f3, GPL-3.0;
@ rewritten): the IRQ vector points at the first word; the payload runs
@ first, on a stack of its own (the IRQ stack is ~0x60 bytes), then tail
@ jumps to the game's handler, which returns to the BIOS itself.
@
@ Layout at NB_PAYLOAD_BASE (the stub and the tests rely on it):
@   +0x00  b hook_entry
@   +0x04  the game's handler, written by handoff.S
@   +0x08  NB_PAYLOAD_MAGIC
@   +0x0C  nb_counts: irqs, vblanks, cb1_runs, cb1_installs, cb1_orig
@   remaining text/data/bss: native MMO agent, its rings, mailbox and stats

#include "nb_layout.h"

    .section .text.start, "ax"
    .arm
    .global _start
_start:
    b       hook_entry
    .global nb_orig_handler
nb_orig_handler:
    .word   0
    .word   NB_PAYLOAD_MAGIC
    .global nb_counts
nb_counts:
    .word   0, 0, 0, 0, 0

    .text
    .arm
hook_entry:
    stmfd   sp!, {lr}               @ the BIOS's lr, for the tail jump
    mov     r2, sp
    ldr     sp, =nb_stack_top
    stmfd   sp!, {r2}               @ the IRQ stack, on ours
    ldr     r0, =nb_irq             @ Thumb C (bit 0 set by the linker)
    mov     lr, pc
    bx      r0
    ldmfd   sp!, {r2}
    mov     sp, r2
    ldmfd   sp!, {lr}
    ldr     r12, =nb_orig_handler
    ldr     r12, [r12]
    cmp     r12, #0
    bxne    r12                     @ the game's handler returns to the BIOS
    bx      lr
    .ltorg

    @ In .data, as explicit zeros: the payload's image must hold it (nothing
    @ clears the top of EWRAM), and a section of nothing but .bss lld leaves
    @ out of the image.
    .data
    .align 3
nb_stack:
    .space  0x200
nb_stack_top:
