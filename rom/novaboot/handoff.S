@ handoff.S -- NovaBoot's entry into Emerald (doc/MMO.md, "Combining with
@ gen3-poke-multiplayer").
@
@ Ported from gen3-poke-multiplayer hw/mbstub/handoff.S (Wired-Ariel,
@ commit a6248f3b696d2c38c15fe5dce226828ea3adde7f, GPL-3.0, as gbagate is).
@ Changed here: the comments translated and shortened; the addresses from
@ pret's symbols (nb_syms.h) and the layout from nb_layout.h instead of
@ constants measured on a ROM; the place to enter AgbMain and its stack
@ bytes passed in by the stub, which read them from the cartridge (stub.c).
@
@ Why it works (their finding, from pret's source): the retail crt0 clears
@ nothing (its RegisterRamReset is under .if MODERN, src/crt0.s), and
@ AgbMain's first instruction is the clear (src/main.c). So code that enters
@ AgbMain past that call is never cleared away. This file is that code: it
@ does what crt0 and the start of AgbMain would, except clearing the top of
@ EWRAM where the payload is, hooks the IRQ vector, and jumps in.
@
@ It runs from the last 512 bytes of EWRAM: it clears EWRAM below the
@ payload (the stub with it), so it cannot live there, and the BIOS's
@ RegisterRamReset clears IWRAM.
@
@ nb_handoff(r0 = where to enter AgbMain, Thumb; r1 = AgbMain's stack bytes)

#include "nb_layout.h"
#include "nb_syms.h"

    .section .handoff, "ax"
    .arm
    .align 2
    .global nb_handoff
nb_handoff:
    mov     r8, r0                  @ kept across the BIOS call: it uses r0-r3
    mov     r9, r1

    @ 1. IRQs off (REG_IME) until the game's own InitIntrHandlers sets it.
    ldr     r1, =0x04000208
    mov     r0, #0
    strh    r0, [r1]

    @ 2. The game's stacks, as pret src/crt0.s sets them, before the BIOS
    @    call: RegisterRamReset runs on the current stack and clears IWRAM
    @    except its last 0x200 bytes, where both stacks are.
    mov     r0, #0x12               @ PSR_IRQ_MODE (I and F clear, as crt0)
    msr     cpsr_c, r0
    ldr     sp, =NB_GAME_SP_IRQ
    mov     r0, #0x1F               @ PSR_SYS_MODE
    msr     cpsr_c, r0
    ldr     sp, =NB_GAME_SP_SYS

    @ 3. RegisterRamReset(RESET_ALL & ~RESET_EWRAM = 0xFE): everything the
    @    game's start would clear, except EWRAM.
    mov     r0, #0xFE
    svc     #0x010000

    @ 4. EWRAM cleared by hand, up to the payload.
    ldr     r0, =0x02000000
    ldr     r1, =NB_PAYLOAD_BASE
    mov     r2, #0
    mov     r3, #0
    mov     r4, #0
    mov     r5, #0
1:  stmia   r0!, {r2-r5}
    cmp     r0, r1
    blo     1b

    @ 5. INTR_VECTOR = IntrMain, as crt0 does.
    ldr     r0, =NB_INTR_MAIN
    ldr     r1, =NB_INTR_VECTOR
    str     r0, [r1]

    @ 6. The start of AgbMain after its clear (pret src/main.c): the
    @    backdrop white, InitGpuRegManager, REG_WAITCNT, InitKeys,
    @    InitIntrHandlers. ARMv4T has no blx: mov lr, pc then bx.
    ldr     r0, =0x05000000
    ldr     r1, =0x7FFF             @ RGB_WHITE
    strh    r1, [r0]
    ldr     r0, =(NB_INIT_GPU_REG_MGR + 1)
    mov     lr, pc
    bx      r0
    ldr     r0, =0x04000204         @ REG_WAITCNT = PREFETCH | WS0_S_1 | WS0_N_3
    ldr     r1, =0x4014
    strh    r1, [r0]
    ldr     r0, =(NB_INIT_KEYS + 1)
    mov     lr, pc
    bx      r0
    ldr     r0, =(NB_INIT_INTR_HANDLERS + 1)
    mov     lr, pc
    bx      r0                      @ INTR_VECTOR is now IntrMain_Buffer, REG_IME 1

    @ 7. The hook: the payload first, the game's handler chained after it.
    @    IRQs off for the two writes, so no VBlank finds the payload with
    @    its chained handler still zero.
    ldr     r1, =0x04000208
    mov     r0, #0
    strh    r0, [r1]
    ldr     r1, =NB_INTR_VECTOR
    ldr     r0, [r1]                @ IntrMain_Buffer
    ldr     r2, =NB_PAYLOAD_BASE
    str     r0, [r2, #NB_PAYLOAD_OFF_ORIG]
    str     r2, [r1]
    ldr     r1, =0x04000208
    mov     r0, #1                  @ as InitIntrHandlers left it
    strh    r0, [r1]

    @ 8. Into AgbMain, with the stack its pushes would have made (it never
    @    returns, but the stack is kept as the game would have it).
    sub     sp, sp, r9
    bx      r8

    .ltorg
    .global nb_handoff_end
nb_handoff_end:
