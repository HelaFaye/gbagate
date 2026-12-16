/*
 * nb_layout.h -- where NovaBoot's pieces live in EWRAM, shared by the stub
 * (C), the handoff and the payload (assembler), and the tests.
 *
 * The top 12 KB of EWRAM, 0x0203D000-0x02040000: above pret's last EWRAM
 * symbol (0x0203CF64), and measured untouched by the game over whole play
 * sessions by gen3-poke-multiplayer (handoff.S's notes there).
 */
#ifndef NB_LAYOUT_H
#define NB_LAYOUT_H

#define NB_PAYLOAD_BASE      0x0203D000   /* the payload: its entry is the IRQ hook */
#define NB_HANDOFF_BASE      0x0203FE00   /* the handoff, used once, at boot */
#define NB_REPORT_ADDR       0x0203FFF0   /* what the stub found (stub.c) */
#define NB_EWRAM_END         0x02040000

#define NB_PAYLOAD_OFF_ORIG  0x04         /* the game's IRQ handler, chained */
#define NB_PAYLOAD_OFF_MAGIC 0x08
#define NB_PAYLOAD_MAGIC     0x41564F4E   /* "NOVA", little-endian */
#define NB_REPORT_MAGIC      0x5442424E   /* "NBBT" */

#define NB_INTR_VECTOR       0x03007FFC
#define NB_GAME_SP_SYS       0x03007E40   /* pret src/crt0.s: IWRAM_END - 0x1C0 */
#define NB_GAME_SP_IRQ       0x03007FA0   /* pret src/crt0.s: IWRAM_END - 0x60 */

#endif
