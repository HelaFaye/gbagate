/*
 * stub.c -- NovaBoot's first stage (doc/MMO.md, "Combining with
 * gen3-poke-multiplayer"): the multiboot program that puts the payload inside
 * a running Emerald.
 *
 * The sequence, after gen3-poke-multiplayer's hw/mbstub (Wired-Ariel, a6248f3,
 * GPL-3.0; read, rewritten here):
 *   the BIOS receives this program over the link cable and runs it from EWRAM,
 *   with the cartridge already in (START + SELECT held at power-on), or
 *   inserted while this program waits (their way);
 *   it checks the cartridge is the Emerald pret's symbols describe;
 *   it copies the payload to the top of EWRAM, which the game never writes
 *   (their measurement: 0x0203D000-0x02040000 untouched over whole sessions),
 *   and the handoff to the last 512 bytes;
 *   handoff.S then does what the game's start would, except clearing that
 *   top, hooks the IRQ vector, and enters AgbMain after its own clear.
 *
 * What it checks, and how it knows where to enter, it reads from the
 * cartridge: no byte of the ROM is in this program. AgbMain (address from
 * pret's symbols) must begin with calls to RegisterRamReset,
 * InitGpuRegManager, InitKeys and InitIntrHandlers, in that order (decoded
 * from the cartridge's own Thumb BL instructions); the game is entered just
 * after the fourth, with the stack AgbMain's pushes before the first would
 * have made.
 *
 * The screen says where it is (the backdrop colour):
 *   red      waiting for the cartridge (none, or not Emerald)
 *   yellow   Emerald found, copying
 *   green    copied and checked, entering the game
 *   blue     Emerald's game code, but its AgbMain is not what pret's
 *            symbols say: another revision. Stops here.
 *   magenta  the payload does not fit below the handoff. Stops here.
 *   cyan     the payload's magic is wrong after the copy. Stops here.
 * A refusal never enters the game: a payload that is not there would leave
 * the IRQ vector pointing at nothing on the first VBlank.
 */

#include <stdint.h>

#include "nb_layout.h"
#include "nb_syms.h"

#define REG_DISPCNT   (*(volatile uint16_t *)0x04000000)
#define REG_IME       (*(volatile uint16_t *)0x04000208)
#define BG_PALETTE    ((volatile uint16_t *)0x05000000)
#define ROM16(a)      (*(volatile const uint16_t *)(uintptr_t)(a))
#define ROM32(a)      (*(volatile const uint32_t *)(uintptr_t)(a))

#define RGB(r, g, b)  ((uint16_t)((r) | ((g) << 5) | ((b) << 10)))
#define RED           RGB(31, 0, 0)
#define YELLOW        RGB(31, 31, 0)
#define GREEN         RGB(0, 31, 0)
#define BLUE          RGB(0, 0, 31)
#define MAGENTA       RGB(31, 0, 31)
#define CYAN          RGB(0, 31, 31)

#define GAMECODE_ADDR 0x080000AC
#define GAMECODE_BPEE 0x45455042u          /* "BPEE", little-endian */

extern const uint8_t nb_payload[], nb_payload_end[];
extern const uint8_t __handoff_lma[], __handoff_start[], __handoff_end[];
extern void nb_handoff(uint32_t resume, uint32_t stack_bytes);

/* What the stub found, for the test and for anyone with a debugger: at the
 * top of the handoff's 512 bytes, which nothing else uses. */
typedef struct {
    uint32_t magic;          /* NB_REPORT_MAGIC once filled */
    uint32_t resume;         /* where the game is entered (Thumb, bit 0 set) */
    uint32_t stack_bytes;    /* AgbMain's pushes before its first call */
    uint32_t payload_bytes;
} nb_report_t;
#define REPORT ((volatile nb_report_t *)NB_REPORT_ADDR)

static void backdrop(uint16_t c) {
    REG_DISPCNT = 0;                       /* mode 0, no layers: the backdrop fills the screen */
    BG_PALETTE[0] = c;
}

static void stop(uint16_t c) {
    backdrop(c);
    for (;;) {
    }
}

/* The target of the Thumb BL pair at a, or 0 if there is none there. */
static uint32_t bl_target(uint32_t a) {
    uint16_t hi = ROM16(a), lo = ROM16(a + 2);
    if ((hi & 0xF800) != 0xF000 || (lo & 0xF800) != 0xF800) {
        return 0;
    }
    int32_t off = (int32_t)(((uint32_t)(hi & 0x7FF) << 12) | ((uint32_t)(lo & 0x7FF) << 1));
    if (off & 0x400000) {
        off -= 0x800000;                   /* 23-bit signed */
    }
    return a + 4 + (uint32_t)off;
}

/* AgbMain as pret's symbols describe it: its first four calls, in order,
 * within its first 64 bytes. On success, where to enter (after the fourth)
 * and the bytes its pushes put on the stack before the first. */
static int check_agbmain(uint32_t *resume, uint32_t *stack_bytes) {
    static const uint32_t want[4] = {
        NB_REGISTER_RAM_RESET, NB_INIT_GPU_REG_MGR, NB_INIT_KEYS, NB_INIT_INTR_HANDLERS,
    };
    uint32_t a = NB_AGBMAIN, end = NB_AGBMAIN + 64, pushed = 0;
    int n = 0;
    while (a < end && n < 4) {
        uint32_t t = bl_target(a);
        if (t) {
            if (t != want[n]) {
                return 0;
            }
            n++;
            a += 4;
            if (n == 4) {
                *resume = a | 1;
                *stack_bytes = pushed;
                return 1;
            }
            continue;
        }
        uint16_t h = ROM16(a);
        if (n == 0) {
            if ((h & 0xFE00) == 0xB400) {          /* push {rlist[, lr]} */
                for (uint32_t b = h & 0x1FF; b; b &= b - 1) {   /* r0-r7 and lr: 4 bytes each */
                    pushed += 4;
                }
            } else if ((h & 0xFF80) == 0xB080) {   /* sub sp, #imm */
                pushed += 4u * (h & 0x7F);
            }
        }
        a += 2;
    }
    return 0;
}

static void copy_words(volatile uint32_t *dst, const uint32_t *src, uint32_t bytes) {
    for (uint32_t i = 0; i < (bytes + 3) / 4; i++) {
        dst[i] = src[i];
    }
}

int main(void) {
    uint32_t resume = 0, stack_bytes = 0;
    REG_IME = 0;
    backdrop(RED);
    while (ROM32(GAMECODE_ADDR) != GAMECODE_BPEE) {
        /* no cartridge yet, or not Emerald: wait (a cartridge put in now is
         * read on the next pass) */
    }
    if (!check_agbmain(&resume, &stack_bytes)) {
        stop(BLUE);
    }
    backdrop(YELLOW);
    uint32_t size = (uint32_t)(nb_payload_end - nb_payload);
    if (NB_PAYLOAD_BASE + size > NB_HANDOFF_BASE) {
        stop(MAGENTA);
    }
    copy_words((volatile uint32_t *)NB_PAYLOAD_BASE, (const uint32_t *)nb_payload, size);
    if (*(volatile uint32_t *)(NB_PAYLOAD_BASE + NB_PAYLOAD_OFF_MAGIC) != NB_PAYLOAD_MAGIC) {
        stop(CYAN);
    }
    copy_words((volatile uint32_t *)__handoff_start, (const uint32_t *)__handoff_lma,
               (uint32_t)(__handoff_end - __handoff_start));
    REPORT->resume = resume;
    REPORT->stack_bytes = stack_bytes;
    REPORT->payload_bytes = size;
    REPORT->magic = NB_REPORT_MAGIC;
    backdrop(GREEN);
    nb_handoff(resume, stack_bytes);       /* does not return */
    stop(CYAN);
    return 0;
}
