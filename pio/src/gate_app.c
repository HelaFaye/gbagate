/*
 * gate_app.c -- the application: a Battle Chip Gate on one side, a screen and
 * an encoder on the other.
 *
 * This is what tasks.c was calling into: gba_link_service() and ui_service()
 * were declared and never defined, so the firmware linked against nothing.
 *
 * The gate loop is four lines and deliberately so. Everything hard already
 * lives in tested modules -- chipgate.c owns the protocol, chipview owns the
 * selection, chipdb owns the data. This file only wires them together.
 */

#include <string.h>
#include <dirent.h>
#include <stdlib.h>
#include <strings.h>
#include <sys/stat.h>

/* esp_err.h does not exist in ESP-IDF; error types are defined in esp_system.h */
#include "esp_system.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"   /* vTaskDelay */
#include "freertos/semphr.h"
#include "esp_rom_sys.h"     /* esp_rom_delay_us, for the memory agent */
#include "esp_cpu.h"         /* esp_cpu_get_cycle_count: the relay's cost */

#include "chipdb.h"
#include "chipgate.h"
#include "board.h"
#include "link_source.h"
#include "mmo_relay.h"
#include "ui_chipview.h"
#include "ui_list.h"
#include "ui_render.h"
#include "ui_screens.h"
#include "printer_mode.h"
#include "ui_event.h"
#include "controls.h"
#include "ir_cdz.h"
#include "ui_romview.h"
#include "ui_settings.h"
#include "chip_slot.h"
#include "chip_reader.h"
#include "link_bridge.h"
#include "settings.h"
#include "gba_multiboot.h"

/* Supplied by port/esp32s3/mb_spi_esp32s3.c on hardware. QEMU has no SPI, so
 * Send Program is a hardware-only mode and says so rather than pretending. */
/* mb_spi_ready_probe(): the memory agent's SI-ready probe; NULL clocks on
 * the fixed gap alone. */
#if defined(GBAGATE_QEMU)
static mb_xfer_fn mb_spi_transfer(void) { return NULL; }
static mb_ready_fn mb_spi_ready_probe(void) { return NULL; }
#else
/* Weak, because the link image has no multiboot and does not build
 * mb_spi_esp32s3.c; NULL is Send Program's "unavailable" path. */
mb_xfer_fn mb_spi_transfer(void);
__attribute__((weak)) mb_xfer_fn mb_spi_transfer(void) { return NULL; }
mb_ready_fn mb_spi_ready_probe(void);
__attribute__((weak)) mb_ready_fn mb_spi_ready_probe(void) { return NULL; }
#endif
/* The port for the length of a send: mb_spi_esp32s3.c borrows the pins from
 * the link engine and sets the SPI up. Weak, for images without it. */
esp_err_t mb_spi_acquire(void);
void      mb_spi_release(void);
__attribute__((weak)) esp_err_t mb_spi_acquire(void) { return ESP_OK; }
__attribute__((weak)) void      mb_spi_release(void) {}
#include "ui_shell.h"
#include "app_modes.h"
#include "applet.h"
#include "esp_random.h"

extern uint32_t tasks_ui_events_dropped(void);

/*
 * Infrared. Weak defaults so images without a transmitter still link and say
 * so; the real ones would live in port/esp32s3/ir_esp32s3.c, which needs a
 * scope before it is worth writing.
 */
bool     ir_ready(void);
uint32_t ir_commands(void);
uint32_t ir_aborted(void);
uint16_t ir_last_command(void);
bool     ir_send(uint16_t cmd);
__attribute__((weak)) bool     ir_ready(void)        { return false; }
__attribute__((weak)) uint32_t ir_commands(void)     { return 0; }
__attribute__((weak)) uint32_t ir_aborted(void)      { return 0; }
__attribute__((weak)) uint16_t ir_last_command(void) { return 0; }
__attribute__((weak)) bool     ir_send(uint16_t c)   { (void)c; return false; }
extern link_bridge_t *tasks_bridge(void);

#if !defined(GBAGATE_QEMU)
#include "gblink_port.h"
extern bool app_gblink_running(void);
extern bool app_usb_is_gblink(void);

_Static_assert((int)GBLINK_HOST_USB == (int)UI_HOST_USB &&
               (int)GBLINK_HOST_SERIAL == (int)UI_HOST_SERIAL &&
               (int)GBLINK_HOST_BRIDGE == (int)UI_HOST_BRIDGE &&
               (int)GBLINK_HOST_LOCAL == (int)UI_HOST_LOCAL &&
               (int)GBLINK_HOST_NET == (int)UI_HOST_NET,
               "ui_screens.h numbers the GB-Link hosts as gblink_port.h does");

/* Link: USB's state, from GB-Link's firmware. False on an image without it. */
static bool gblink_page_state(ui_gblink_t *g) {
    if (!app_gblink_running()) {
        return false;
    }
    gblink_state_t st;
    gblink_state(&st);
    *g = (ui_gblink_t){
        .usb_is_gblink = app_usb_is_gblink(),
        .configured    = st.usb_configured,
        .mode          = st.mode,
        .owner         = st.owner,
        .status        = st.last_status,
        .host_seen     = st.frames[GBLINK_HOST_USB] + st.frames[GBLINK_HOST_SERIAL] +
                         st.frames[GBLINK_HOST_BRIDGE] + st.frames[GBLINK_HOST_NET] != 0,
    };
    return true;
}
#endif

/* Link: Online, below with its handlers. */
#if !defined(GBAGATE_QEMU)
#include "celio.h"
#include "net_esp32s3.h"
#include "radio_mode_esp32s3.h"
#endif
static void online_gather(ui_online_t *o);
static void online_retry(void);
static void online_restart(void);
static int  s_local_players;   /* GBAs on this board's cable, as set (Link: Online) */
static int  s_players;         /* ... and the session's size, 2-4                 */
static int  s_online_row;      /* the row the encoder sets: UI_ONLINE_ROW_*       */

#if !defined(GBAGATE_QEMU)
#include "gbl_peer.h"
/* The wireless link cable (port/esp32s3/peer_espnow_esp32s3.c,
 * port/gblink/peer_glue.cpp). The radio coordinator owns its lifecycle. */
bool             wireless_cable_peer_mac(uint8_t mac[6]);
const gbl_peer_t *gblink_peer_state(void);
#endif

/*
 * The chip reader, when one is fitted. Weak defaults so the gate and link
 * images -- which have no reader connector -- still link and report honestly
 * that there is nothing to read.
 */
bool chip_reader_detect(bool *advance, bool *beast);
__attribute__((weak)) bool chip_reader_detect(bool *a, bool *b) {
    if (a) *a = false;
    if (b) *b = false;
    return false;
}
/*
 * Same for the bus the reader sits on. gate_scan_chip() names both, and only
 * the full image builds i2c_esp32s3.c, so without these the gate and link
 * hardware images failed to link (found by the first idf.py hardware build).
 * NULL is gate_scan_chip()'s "no reader" path.
 */
#if !defined(GBAGATE_QEMU)
const chip_bus_io_t *chip_reader_bus(void);
void                *chip_reader_ctx(void);
__attribute__((weak)) const chip_bus_io_t *chip_reader_bus(void) { return NULL; }
__attribute__((weak)) void                *chip_reader_ctx(void) { return NULL; }
#endif
static uint16_t gate_scan_chip(bool advance, bool beast);
static const char *chip_name_for(cg_game_t game, uint16_t id);
#include "variant.h"

static const char *TAG = "gate";

/* ---- embedded databases ------------------------------------------------ */
/*
 * EMBED_FILES puts each .chdb straight in flash and gives us its bounds. No
 * filesystem involved, so a gate works with nothing plugged in -- which
 * matters, because the USB volume is unavailable exactly when a PC has it.
 */
#if defined(GBAGATE_HAS_CHIPDB)
#define DB_SYM(name) \
    /* __asm__ rather than asm: the latter is a GNU extension that a strict
     * -std=c11 compiler rejects, which stopped the host lint from ever
     * looking at this file. ESP-IDF's toolchain accepts both. */ \
    extern const uint8_t name##_start[] __asm__("_binary_" #name "_chdb_start"); \
    extern const uint8_t name##_end[]   __asm__("_binary_" #name "_chdb_end");

DB_SYM(bn4r) DB_SYM(bn4b) DB_SYM(bn5p) DB_SYM(bn5c) DB_SYM(bn6g) DB_SYM(bn6f)

static const struct {
    cg_game_t      game;
    const char    *label;
    const uint8_t *start, *end;
} k_databases[] = {
    { CG_GAME_BN4,    "bn4r", bn4r_start, bn4r_end },
    { CG_GAME_BN4,    "bn4b", bn4b_start, bn4b_end },
    { CG_GAME_BN5,    "bn5p", bn5p_start, bn5p_end },
    { CG_GAME_BN5,    "bn5c", bn5c_start, bn5c_end },
    { CG_GAME_BN6_US, "bn6g", bn6g_start, bn6g_end },
    { CG_GAME_BN6_US, "bn6f", bn6f_start, bn6f_end },
};
#define DB_COUNT (sizeof k_databases / sizeof k_databases[0])
#endif

/* ---- state ------------------------------------------------------------- */

static chipgate_t  s_gate;
/* The chip list, its view and favourites are the Battle Chip applet's now
 * (applets/battle_chip.c); this file keeps the gate it drives. */

/*
 * The shell was compiled, tested and never drawn: ui_service() went straight
 * to the chip screen, so all seven modes were unreachable and the device
 * booted into a chip list with no way out. This is the dispatcher it was
 * missing.
 */
/*
 * Forward declarations. ui_service() calls into the mode entry points, which
 * are defined below it, and C's implicit-declaration rule turns that into a
 * guessed prototype rather than an error until the real definition disagrees.
 * Nothing on the host compiles this file, so the first thing to notice was the
 * ESP-IDF build with -Werror.
 */
void gate_enter_mode(app_mode_t mode, cg_game_t game);
void gate_note_input_mode(int actual);
/* The input mode the hardware was last brought up in (0xFF: none yet). */
static uint8_t s_applied_input = 0xFF;
int  input_hw_set_mode(int mode);
void gate_apply_display_settings(void);
void gate_shell_start(uint32_t caps);
bool gate_send_chip(uint16_t wire_id);
bool gate_open_database(const char *label);

/* Display glue, defined in port/esp32s3/st7735_*.c. */
extern uint16_t *st7735_framebuffer(void);
extern void      st7735_mark_all_dirty(void);
extern size_t    st7735_flush(void);

#if !defined(GBAGATE_QEMU)
/*
 * Weak default. The real probe lives in port/esp32s3/i2c_esp32s3.c and is only
 * built into the full image, so the gate and link images -- which have no
 * reader connector -- still link, and report "not fitted", which hides Read
 * Chip. That is the honest answer when nothing can read a chip.
 */
__attribute__((weak)) bool chip_reader_probe(void) { return false; }
#endif

/* ---- Send Program ------------------------------------------------------- */

static rom_catalog_t s_cat;
static romview_t     s_roms;
static char          s_send_status[32];
static const char   *s_send_advice = "";   /* the line under the status */
static uint32_t      s_send_pct;

/*
 * Storage. Declared unconditionally so every build type-checks the calls; the
 * weak definitions below cover images that have no storage, and QEMU, which
 * has no USB peripheral at all.
 */
bool            msc_storage_available(void);
bool            msc_rescan(rom_catalog_t *cat, uint32_t logo_reference);
const rom_io_t *msc_io(void);

#if 1   /* always: see the note above */
/*
 * Weak, so port/esp32s3/usb_msc_esp32s3.c replaces them by simply existing.
 * Under emulation nothing does, and Send Program correctly reports that there
 * is no storage rather than offering an empty list as if the drive were blank.
 */
__attribute__((weak)) bool msc_storage_available(void) { return false; }
__attribute__((weak)) bool msc_rescan(rom_catalog_t *c, uint32_t logo) {
    (void)c; (void)logo; return false;
}
__attribute__((weak)) const rom_io_t *msc_io(void) { return NULL; }
#endif

/*
 * The SD card (port/esp32s3/sd_esp32s3.c), when there is no USB drive: the
 * carriers and any board built without USB storage. It was written and never
 * called, so no board read its card. Weak for the QEMU image, which has none.
 */
bool            sd_mounted(void);
bool            sd_rescan(rom_catalog_t *cat, uint32_t logo_reference);
const rom_io_t *sd_io(void);
__attribute__((weak)) bool sd_mounted(void) { return false; }
__attribute__((weak)) bool sd_rescan(rom_catalog_t *c, uint32_t logo) {
    (void)c; (void)logo; return false;
}
__attribute__((weak)) const rom_io_t *sd_io(void) { return NULL; }

/* Where programs come from: the USB drive if there is one, else the card. */
static bool storage_available(void) { return msc_storage_available() || sd_mounted(); }
static bool storage_rescan(rom_catalog_t *cat) {
    return msc_storage_available() ? msc_rescan(cat, 0) : sd_rescan(cat, 0);
}
static const rom_io_t *storage_io(void) {
    return msc_storage_available() ? msc_io() : sd_mounted() ? sd_io() : NULL;
}

/* ---- persistence -------------------------------------------------------- */

static settings_t s_settings;

/* Real implementations in port/esp32s3/nvs_store.c; weak here so images
 * without persistence still link and simply run on defaults. */
const settings_io_t *nvs_settings_io(void);
__attribute__((weak)) const settings_io_t *nvs_settings_io(void) { return NULL; }

/*
 * Saving is deferred rather than immediate. Every favourite toggle is a flash
 * write otherwise, and flash writes suspend the instruction cache -- the one
 * thing the link task cannot tolerate. Marking dirty and flushing when a mode
 * is left keeps writes to the moments nothing is being clocked.
 */
static bool s_settings_dirty;

static void settings_touch(void) { s_settings_dirty = true; }

static void settings_flush(void) {
    /* Favourites arrive already in s_settings: the Battle Chip applet writes
     * them through env.favorites and asks for a save (settings_touch). */
    if (!s_settings_dirty) {
        return;
    }
    if (settings_save(&s_settings, nvs_settings_io(), NULL)) {
        s_settings_dirty = false;
    }
}

/* ---- USB storage handover ----------------------------------------------- */

esp_err_t msc_release_to_host(void);
esp_err_t msc_claim_from_host(void);
__attribute__((weak)) esp_err_t msc_release_to_host(void) { return ESP_FAIL; }
__attribute__((weak)) esp_err_t msc_claim_from_host(void) { return ESP_FAIL; }

static bool s_exposed;
static ui_settings_t s_setedit;

/* ---- controls ----------------------------------------------------------- */

/*
 * The input object belongs to whichever driver is running -- buttons_esp32s3.c
 * on hardware, input_qemu.c under emulation. Weak default so an image with
 * neither still links; the screens then bind against nothing and fall back to
 * an empty hint rather than a wrong one.
 */
ui_input_t *input_active(void);
__attribute__((weak)) ui_input_t *input_active(void) { return NULL; }

static controls_t s_controls;
static uint32_t   s_bound_set;   /* what the current screen asked for */

/*
 * Declare a screen's controls. Cheap enough to call every frame, and doing so
 * means a screen cannot forget to rebind after the input mode is changed from
 * the Settings screen -- which would otherwise leave the previous mode's
 * bindings, and a footer describing hardware that is no longer selected.
 */
static const char *screen_controls(uint32_t wanted) {
    ui_input_t *in = input_active();
    if (!in) {
        return "";
    }
    if (wanted != s_bound_set || s_controls.in != in ||
        s_controls.mode != in->mode) {
        controls_bind(&s_controls, in, wanted);
        s_bound_set = wanted;
    }
    return controls_hint(&s_controls);
}

/* The board's two keys, for footers that say what each does here. */
static ui_keys_t page_keys(void) {
    /* Bound for its side effect: it sets which buttons need a long press.
     * The footer itself is the page's, not the binding table's. */
    (void)screen_controls(CTRL_BIT(CTRL_CONFIRM) | CTRL_BIT(CTRL_CANCEL));
    return ui_keys_for((int)s_settings.input_mode);
}

/* What a plain page offers: confirm and back, nothing else. */
#define CTRLS_PAGE   (CTRL_BIT(CTRL_CONFIRM) | CTRL_BIT(CTRL_CANCEL))

/* A list: movement as well. */
#define CTRLS_LIST   (CTRLS_PAGE | CTRL_BIT(CTRL_PREV) | CTRL_BIT(CTRL_NEXT) | \
                      CTRL_BIT(CTRL_PAGE_PREV) | CTRL_BIT(CTRL_PAGE_NEXT))

/* The chip screen: everything. */

static ui_shell_t s_shell;
static bool       s_shell_ready;

/*
 * The dispatcher.
 *
 * app_modes.c has existed and been tested since 25 Aug with nothing in the
 * firmware calling it: shell_select() set SHELL_SCREEN_RUNNING, ui_service()
 * called gate_enter_mode() by hand, and no mode had a teardown at all. Every
 * mode now enters and leaves through here, so a single exit path runs the
 * claim-back, the settings flush and the chip cancel that used to be scattered
 * through the event handling -- and reached only via the Back key.
 */
static app_dispatch_t s_dispatch;

/*
 * Why the last attempt to start a mode failed. Held separately because
 * app_dispatch_from_shell() resets last_status to OK as soon as the shell
 * leaves the running screen, which is exactly the moment we want to explain.
 */
static app_dispatch_status_t s_last_refusal = APP_DISPATCH_OK;

static uint32_t s_last_transfer_ms;

static uint32_t s_transfers;
static uint32_t s_chips_sent;
static char     s_status[32] = "WAITING";

/*
 * How long a chip may sit undelivered before the gate gives up on it. A
 * frame-paced game completes the 81 transfers a chip needs in about 1.4 s, so
 * three seconds is comfortably past "slow" and well short of "the user has
 * noticed nothing is happening".
 */
#define GATE_STALL_MS 3000

/*
 * Self-test sends a chip on its own. Two of the ROM's six checks -- that a chip
 * arrives in slot 5, and that it retires after exactly nine rotations -- cannot
 * pass unless something sends one, and requiring a human to press a button
 * halfway through an automated run makes it not automated.
 *
 * The value matters. A watcher on the far end identifies slots by position,
 * and position can drift, so the test chip must not be a value either rolling
 * counter can take. DATA0 is 8-bit and eventually takes every value up to
 * 0xFF; DATA1 always has its low ten bits clear. 0x0101 avoids both and is a
 * real chip in every database. Chip 1 does not -- the counter reaching 0x0001
 * reads as a chip arriving, which is how this was found.
 */
#define SELFTEST_CHIP        0x0101u
#define SELFTEST_SETTLE      40      /* transfers to let the link settle   */

/*
 * Transfers to leave empty between chips. The gate retires a chip the instant
 * its ninth repeat goes out, so a firmware that reloads immediately puts the
 * next chip in slot 5 before the far end has seen the slot empty even once --
 * and from out there the two deliveries are one impossibly long one.
 *
 * Slot 5 comes round every nine transfers, so two full rotations is enough to
 * guarantee at least one observed gap, with margin for a dropped frame.
 */
#define SELFTEST_COOLDOWN    20

static bool     s_selftest;
static uint32_t s_selftest_sent;
static uint32_t s_selftest_ready;

/* ---- database ---------------------------------------------------------- */

/*
 * Give the gate a game's identity by database label. QEMU calls this at boot
 * (tasks.c) so the emulated gate answers before any UI has run; on hardware
 * the Battle Chip applet starts the gate through env.gate_start.
 */
bool gate_open_database(const char *label) {
#if defined(GBAGATE_HAS_CHIPDB)
    for (unsigned i = 0; i < DB_COUNT; i++) {
        if (strcmp(k_databases[i].label, label) != 0) {
            continue;
        }
        chipdb_t db;
        size_t size = (size_t)(k_databases[i].end - k_databases[i].start);
        if (!chipdb_open(&db, k_databases[i].start, size)) {
            ESP_LOGE(TAG, "%s failed to open (%u bytes) -- truncated embed?",
                     label, (unsigned)size);
            return false;
        }
        chipgate_init(&s_gate, k_databases[i].game);
        ESP_LOGI(TAG, "%s: %u chips, gate id %04X",
                 label, chipdb_count(&db), s_gate.gate_id);
        return true;
    }
    ESP_LOGE(TAG, "no embedded database called '%s'", label);
#else
    (void)label;
    ESP_LOGE(TAG, "this image was built without chip databases");
#endif
    return false;
}

/* ---- the gate ---------------------------------------------------------- */

/*
 * One transfer. Called in a tight loop from the link task on core 1.
 *
 * The staging order is the part that matters: the answer must be handed to the
 * source *before* the parent clocks our slot, which is why chipgate_step()
 * runs on the word we just received and stages immediately rather than
 * deferring to the next iteration.
 */
/* ---- Link: NovaBoot (doc/MMO.md) ----------------------------------------
 *
 * The in-game agent's words go to the relay (src/mmo_relay.c) instead of the
 * gate, and the server's messages come back to it, from the link task and
 * the server's task: one lock between them.
 */
static mmo_relay_t       s_mmo;
static volatile bool     s_mmo_on;
static SemaphoreHandle_t s_mmo_lock;
static void novaboot_gather(ui_novaboot_t *o);   /* for the mode's page */

/* The relay's cost, in CPU cycles under its lock (the part of the board's
 * work that grows with the players in sight): for the scale test's stats
 * line (mode_tick_novaboot), measured with the lock held. */
static uint64_t s_mmo_cycles;
static uint32_t s_mmo_cycles_max;
static uint32_t s_mmo_stats_ms;

static inline void mmo_cost(uint32_t c0) {
    const uint32_t d = esp_cpu_get_cycle_count() - c0;
    s_mmo_cycles += d;
    if (d > s_mmo_cycles_max) {
        s_mmo_cycles_max = d;
    }
}

/* The server's transport: the hybrid emulator image's UART tunnel
 * (port/esp32s3/mmo_uart_esp32s3.c). Weak: no other image has one. */
void mmo_net_send(const mn_msg_t *m);
__attribute__((weak)) void mmo_net_send(const mn_msg_t *m) { (void)m; }
/* port/esp32s3/mmo_uart_esp32s3.c: messages taken from the server, frames dropped */
void mmo_net_counts(uint32_t *msgs, uint32_t *bad);
__attribute__((weak)) void mmo_net_counts(uint32_t *msgs, uint32_t *bad) { *msgs = 0; *bad = 0; }

/* The board is the agent's Multi-Play parent and sets the link's pace: a
 * transfer every NOVABOOT_LINK_PERIOD_US at most, 12 a frame (a frame is
 * 16743 us). Six a frame fell behind with 16 players in sight, 12 kept up
 * (test/mgba/novaboot_scale.py, doc/MMO.md). The PHY's (gba_link_esp32s3.c);
 * weak, a no-op, where there is none (the QEMU images, where the test's
 * cable stands in for it). */
#define NOVABOOT_LINK_PERIOD_US 1395u
void gba_link_gate_parent(uint32_t period_us);
__attribute__((weak)) void gba_link_gate_parent(uint32_t period_us) { (void)period_us; }

static void mmo_send(void *ctx, const mn_msg_t *m) {
    (void)ctx;
    mmo_net_send(m);
}

void mmo_from_server(const mn_msg_t *m) {
    if (!s_mmo_on || !s_mmo_lock) {
        return;
    }
    xSemaphoreTake(s_mmo_lock, portMAX_DELAY);
    const uint32_t c0 = esp_cpu_get_cycle_count();
    mmo_relay_net(&s_mmo, m);
    mmo_cost(c0);
    xSemaphoreGive(s_mmo_lock);
}

void gba_link_service(void) {
    const link_source_t *src = link_source_active();
    if (!src || !src->poll) {
        vTaskDelay(pdMS_TO_TICKS(100));
        return;
    }

    uint16_t from_game;
    if (!src->poll(&from_game, 50)) {
        /*
         * No transfer. A chip only leaves the gate when the rotation reaches
         * its slot, which takes 81 transfers -- so if the parent stops
         * clocking mid-chip, chip_id never clears and chipgate_load() refuses
         * every future chip with BUSY, for ever.
         *
         * That is not hypothetical: it is what happens when the tester ROM
         * finishes and stops driving, and it is what happens on real hardware
         * when someone unplugs the cable. Give up on the chip rather than
         * wedging the interface.
         */
        uint32_t now = (uint32_t)(esp_timer_get_time() / 1000);
        if (chipgate_busy(&s_gate) && s_last_transfer_ms &&
            (now - s_last_transfer_ms) > GATE_STALL_MS) {
            chipgate_clear(&s_gate);
            snprintf(s_status, sizeof s_status, "LINK STALLED");
            s_last_transfer_ms = 0;
        }
        return;
    }

    s_last_transfer_ms = (uint32_t)(esp_timer_get_time() / 1000);

    if (s_mmo_on) {
        xSemaphoreTake(s_mmo_lock, portMAX_DELAY);
        const uint32_t c0 = esp_cpu_get_cycle_count();
        uint16_t back = mmo_relay_word(&s_mmo, from_game);
        mmo_cost(c0);
        xSemaphoreGive(s_mmo_lock);
        src->stage(back);
        s_transfers++;
        return;
    }

    /*
     * Two chips, spaced far enough apart that the first has retired. The
     * second is what proves the slot really freed rather than the first
     * simply never having been counted.
     */
    if (s_selftest && chipgate_connected(&s_gate) && !chipgate_busy(&s_gate)) {
        if (s_selftest_ready == 0) {
            s_selftest_ready = s_transfers + SELFTEST_SETTLE;
        }
        if (s_selftest_sent < 2 && s_transfers >= s_selftest_ready) {
            if (chipgate_load(&s_gate, SELFTEST_CHIP)) {
                s_selftest_sent++;
                s_selftest_ready = 0;   /* re-armed by the cooldown below */
                snprintf(s_status, sizeof s_status, "TEST CHIP %u",
                         (unsigned)s_selftest_sent);
            }
        }
    }

    uint16_t answer = chipgate_step(&s_gate, from_game);
    src->stage(answer);
    s_transfers++;

    if (chipgate_take_consumed(&s_gate)) {
        s_chips_sent++;
        /* Leave the slot visibly empty before reloading. See SELFTEST_COOLDOWN. */
        s_selftest_ready = s_transfers + SELFTEST_COOLDOWN;
    }
}

/* Called from the UI when the user slots a chip in. */
bool gate_send_chip(uint16_t wire_id) {
    if (!chipgate_load(&s_gate, wire_id)) {
        snprintf(s_status, sizeof s_status, "BUSY");
        return false;
    }
    snprintf(s_status, sizeof s_status, "SENT %04X", wire_id);
    return true;
}

/* ---- the screen -------------------------------------------------------- */

/* UI events: src/ui_event.h. */

/*
 * A running mode that has no screen of its own used to render nothing at all,
 * which looks exactly like a freeze: the panel keeps showing whatever was on it
 * when the mode was entered, and only Back gets out. Every mode now draws
 * something, even if that something is just its own name.
 */
static void render_mode_screen(void)
{
    uint16_t *fb = st7735_framebuffer();
    if (!fb) {
        return;
    }
    ui_canvas_t canvas = { fb, UI_SCREEN_W, UI_SCREEN_H };
    const char *title = shell_chosen_name(&s_shell);
    ui_keys_t   keys  = page_keys();
    ui_page_t   page;

    if (!app_dispatch_running(&s_dispatch)) {
        /* The shell is on the running screen with nothing behind it, which is
         * what a refused enter() looks like. */
        ui_page_refused(&page, title, &keys, (int)s_dispatch.last_status);
    } else {
        /* A mode with no screen. app_mode_route() gives every mode the menu
         * reaches one, and test_modes checks it; this is the last resort. */
        ui_page_status(&page, title, &keys, s_status);
    }

    ui_render_page(&canvas, &page);
    st7735_mark_all_dirty();
    st7735_flush();
}

static void send_progress(void *ctx, uint32_t sent, uint32_t total)
{
    (void)ctx;
    s_send_pct = total ? (sent * 100u) / total : 0;
}

/*
 * Send the selected program.
 *
 * Staging first, then transferring, with the file handle closed in between --
 * see the staging rule in rom_catalog.h. The whole thing blocks the UI task
 * for the duration, which is deliberate: the user pressed send, a progress
 * screen is the expected response, and interleaving it with menu input would
 * mean handling a cancel mid-transfer that the protocol has no way to express.
 */
static void send_program(void)
{
    const rom_entry_t *e = romview_current(&s_roms);
    if (!e || !romview_selectable(&s_roms, s_roms.cursor)) {
        return;
    }

    /*
     * Checked before the 256 KB staging buffer is taken, not after. With no SPI
     * master in this image -- QEMU -- mb_send() answers MB_ERR_ARGS, and "bad
     * arguments" describes the call rather than the cause: nothing here can
     * drive the clock.
     */
    mb_xfer_fn xfer_fn = mb_spi_transfer();
    if (!xfer_fn) {
        snprintf(s_send_status, sizeof s_send_status, "no link port");
        s_send_advice = "this board can't send";
        return;
    }

    /*
     * 256 KB, allocated for the transfer and released after.
     *
     * As a static array this sat in .bss for the life of the device and
     * overflowed DRAM by ~3 KB: the S3 has about 320 KB total and ESP-IDF,
     * FreeRTOS, TinyUSB and the framebuffer want most of it. Reserving the
     * largest buffer in the project permanently, for a mode used occasionally,
     * was the wrong trade -- and it failed at link time rather than at runtime,
     * which is the good outcome.
     *
     * PSRAM first: the transfer is SPI-master paced, so a slower buffer only
     * stretches clocks the GBA is waiting on anyway. Internal DRAM is the
     * fallback for boards without PSRAM, and the failure is reported rather
     * than crashed on.
     */
    uint8_t *staging = heap_caps_malloc(MB_MAX_SIZE, MALLOC_CAP_SPIRAM);
    if (!staging) {
        staging = heap_caps_malloc(MB_MAX_SIZE, MALLOC_CAP_8BIT);
    }
    if (!staging) {
        snprintf(s_send_status, sizeof s_send_status, "out of memory");
        s_send_advice = "restart gbagate";
        return;
    }

    uint32_t len = 0;

    /* The instruction comes first: the GBA has to be switched on with no
     * cartridge while we wait, and saying so only after loading the file
     * wasted the seconds the loading took. */
    snprintf(s_send_status, sizeof s_send_status, "loading the file");
    s_send_advice = "turn on the GBA, no cart";
    s_send_pct = 0;

    const rom_io_t *io = storage_io();
    if (!io || !rom_stage(&s_cat, s_roms.cursor, io, NULL,
                          staging, MB_MAX_SIZE, &len)) {
        snprintf(s_send_status, sizeof s_send_status, "can't read the file");
        s_send_advice = "check it on the PC";
        heap_caps_free(staging);
        return;
    }

    snprintf(s_send_status, sizeof s_send_status, "waiting for the GBA");
    s_send_advice = "turn it on, no cart";
    s_send_pct = 0;

    if (mb_spi_acquire() != ESP_OK) {
        snprintf(s_send_status, sizeof s_send_status, "link port busy");
        s_send_advice = "restart gbagate";
        heap_caps_free(staging);
        return;
    }

    mb_session_t mb;
    mb_init(&mb, xfer_fn, NULL);
    mb.progress = send_progress;

    mb_result_t r = mb_send(&mb, staging, len);
    mb_spi_release();
    snprintf(s_send_status, sizeof s_send_status, "%s",
             ui_send_result_text((int)r, &s_send_advice));
    if (r == MB_OK) {
        s_send_pct = 100;
    }
    ESP_LOGI(TAG, "send: %s", mb_result_name(r));

    heap_caps_free(staging);
}

/*
 * The four modes whose whole interface is a page of facts and one button.
 * Written together because they share the shape; splitting them would be four
 * copies of the same event handling.
 */
/*
 * Read whichever slot has a chip in it and decode a wire ID.
 *
 * The bus and the reader are both already tested; this is only the join. A
 * failed scan returns CG_CHIP_NONE rather than a plausible ID, because a wrong
 * ID sends the wrong chip and looks like a database fault.
 */
static uint16_t gate_scan_chip(bool advance, bool beast)
{
#if defined(GBAGATE_QEMU)
    (void)advance; (void)beast;
    return CG_CHIP_NONE;   /* no I2C under emulation */
#else
    extern const chip_bus_io_t *chip_reader_bus(void);
    extern void               *chip_reader_ctx(void);

    const chip_bus_io_t *bus = chip_reader_bus();
    if (!bus) {
        return CG_CHIP_NONE;
    }

    chip_slots_t slots;
    chip_slots_init(&slots, bus, chip_reader_ctx());

    chip_family_t fam;
    uint16_t pads;
    if (chip_slots_scan(&slots, advance, beast, &fam, &pads) != SLOT_SCAN_OK) {
        return CG_CHIP_NONE;
    }

    chip_reader_t rd;
    chip_reader_init(&rd, fam, NULL, NULL);
    return chip_reader_decode(&rd, pads);
#endif
}

static void render_settings(const ui_event_t *e, bool have_event)
{
    if (have_event && e) {
        if (e->type == UI_EVENT_ENCODER) {
            uiset_move(&s_setedit, e->a);
        } else if (e->type == UI_EVENT_CHIP_SENT) {
            uiset_toggle_edit(&s_setedit);
        }
    }

    if (uiset_dirty(&s_setedit)) {
        settings_touch();
        uiset_clear_dirty(&s_setedit);
        /* Against the mode the hardware has (s_applied_input), not the
         * setting as it stood when this first ran: by then the edit had
         * already changed it, and the first change was never applied. */
        if (s_settings.input_mode != s_applied_input) {
            const int got = input_hw_set_mode((int)s_settings.input_mode);
            gate_note_input_mode(got);
            if (got < 0) {
                s_applied_input = s_settings.input_mode;   /* not again each redraw */
            }
        }
        /* Apply immediately: an offset you cannot see change is one you cannot
         * calibrate by eye, which is the only way it gets calibrated. */
        if (uiset_display_affected(&s_setedit)) {
            gate_apply_display_settings();
        }
    }

    uint16_t *fb = st7735_framebuffer();
    if (!fb) {
        return;
    }
    ui_canvas_t canvas = { fb, UI_SCREEN_W, UI_SCREEN_H };
    ui_keys_t keys = page_keys();
    ui_render_menu(&canvas, "Settings", uiset_label, &s_setedit,
                   uiset_rows(&s_setedit), s_setedit.cursor,
                   /* The editor's own hint says whether turning changes the
                    * value or the selection, which no binding table knows. */
                   uiset_footer(&s_setedit, &keys));
    st7735_mark_all_dirty();
    st7735_flush();
}

/* ---- GB Printer ------------------------------------------------------------- */

/*
 * The board as a Game Boy Printer: GB-Link's printer mode as the local host
 * (port/gblink/printer_glue.cpp); src/printer_mode.c decodes what it sends
 * and stores each print as a PNG under PRINTS/ on the SD card, or on the
 * board's own drive when there is no card (port/esp32s3/print_store_esp32s3.c).
 * The page shows the print, the encoder scrolls a long one.
 */
static printer_mode_t *s_printer;   /* ~60 KB, only while the mode runs */
static int             s_print_scroll;

/* Weak: images (QEMU) with no drive to store prints on. */
bool print_store_save(const uint8_t *png, size_t n, char *name, size_t cap);
__attribute__((weak)) bool print_store_save(const uint8_t *png, size_t n, char *name, size_t cap) {
    (void)png; (void)n; (void)name; (void)cap;
    return false;
}

static size_t printer_read(void *ctx, uint8_t *out, size_t cap) {
    (void)ctx;
#if defined(GBAGATE_QEMU)
    (void)out; (void)cap;
    return 0;                  /* no adapter in the emulated board */
#else
    return gblink_printer_read(out, cap);
#endif
}

static bool printer_save(void *ctx, const uint8_t *png, size_t n, char *name, size_t cap) {
    (void)ctx;
    return print_store_save(png, n, name, cap);
}

static void render_printer(const ui_event_t *e, bool have_event)
{
    const char *title = shell_chosen_name(&s_shell);
    ui_keys_t   keys  = page_keys();
    const gbp_t *pic  = s_printer ? &s_printer->gbp : NULL;
    const char *note  = s_printer && s_printer->note[0] ? s_printer->note : NULL;
    if (have_event && e && e->type == UI_EVENT_ENCODER && pic) {
        const int max = ui_print_scroll_max(pic, note);
        s_print_scroll += e->a > 0 ? 8 : -8;
        s_print_scroll = s_print_scroll < 0 ? 0 : s_print_scroll > max ? max : s_print_scroll;
    }
    uint16_t *fb = st7735_framebuffer();
    if (!fb) {
        return;
    }
    ui_canvas_t canvas = { fb, UI_SCREEN_W, UI_SCREEN_H };
    ui_render_print(&canvas, title, &keys, pic, s_print_scroll, note);
    st7735_mark_all_dirty();
    st7735_flush();
}

static bool mode_enter_printer(void *ctx, cg_game_t game, bool has_game) {
    (void)ctx; (void)game; (void)has_game;
    const printer_io_t io = { printer_read, printer_save, NULL };
    /* PSRAM when the board has it: nothing here is timing-critical */
    if (!s_printer) s_printer = heap_caps_malloc(sizeof *s_printer, MALLOC_CAP_SPIRAM);
    if (!s_printer) s_printer = heap_caps_malloc(sizeof *s_printer, MALLOC_CAP_8BIT);
    if (!s_printer) {
        return false;          /* the menu says the mode did not start */
    }
    printer_mode_init(s_printer, &io, (uint32_t)(esp_timer_get_time() / 1000));
    s_print_scroll = 0;
#if !defined(GBAGATE_QEMU)
    gblink_printer_start();
#endif
    return true;
}

static void mode_exit_printer(void *ctx) {
    (void)ctx;
#if !defined(GBAGATE_QEMU)
    gblink_printer_stop();
#endif
    heap_caps_free(s_printer);
    s_printer = NULL;
}

static void mode_tick_printer(void *ctx) {
    (void)ctx;
    if (s_printer && printer_mode_tick(s_printer, (uint32_t)(esp_timer_get_time() / 1000))) {
        s_print_scroll = 0;    /* a new print: from its top */
    }
}

static void render_simple_mode(const ui_event_t *e, bool have_event)
{
    const char *title = shell_chosen_name(&s_shell);
    ui_keys_t   keys  = page_keys();
    const ui_keys_t *footer = &keys;   /* the builders take it as footer */
    ui_page_t   page;
    ui_page_init(&page, title, NULL);

    switch (s_shell.chosen_mode) {

#if !defined(GBAGATE_QEMU)
    case APP_MODE_LINK_WIRELESS: {
        uint8_t mac[6];
        bool locked = wireless_cable_peer_mac(mac);
        ui_page_wireless(&page, title, footer, gblink_peer_state(),
                         locked ? mac : NULL,
                         air_link_name((air_link_t)s_settings.air_link));
        break;
    }
#endif

    case APP_MODE_LINK_ONLINE: {
        ui_online_t on;
        online_gather(&on);
        /* before the session links, the click moves between Players and
         * Local Players and turning sets the one marked; a session not yet
         * linked starts again for the new numbers (a Multi-Play link is
         * created differently from a one-cable one). After a failed or
         * finished session the click starts a new one. */
        const bool setting = ui_online_setting(&on);
        if (have_event && e && e->type == UI_EVENT_CHIP_SENT) {
            if (setting) s_online_row = !s_online_row;
            else online_retry();
            on.row = s_online_row;
        }
        if (have_event && e && e->type == UI_EVENT_ENCODER && setting) {
            const int players = s_players, local = s_local_players;
            ui_online_step(&s_players, &s_local_players, s_online_row, e->a);
            if (s_players != players || s_local_players != local) online_restart();
            on.players = s_players;
            on.local_players = s_local_players;
        }
        ui_page_online(&page, title, footer, &on);
        break;
    }

#if defined(GBAGATE_QEMU)
    case APP_MODE_LINK_USB:
    case APP_MODE_LINK_WIRELESS:   /* QEMU has no radio: the UART bridge */
        ui_page_link_usb(&page, title, footer, tasks_bridge());
        break;
#else
    case APP_MODE_LINK_USB: {
        /* The GB-Link adapter itself: what a PC's app is running on it. */
        ui_gblink_t g;
        bool have = gblink_page_state(&g);
        ui_page_gblink(&page, title, footer, have ? &g : NULL);
        break;
    }
#endif

    case APP_MODE_INFRARED: {
        ui_ir_t ir = {
            .ready    = ir_ready(),
            .commands = ir_commands(),
            .aborted  = ir_aborted(),
            .last     = ir_last_command(),
        };
        ui_page_infrared(&page, title, footer, &ir);
        if (have_event && e && e->type == UI_EVENT_CHIP_SENT && ir.ready) {
            ir_send(ir.last);
        }
        break;
    }

    case APP_MODE_USB_STORAGE:
        if (have_event && e && e->type == UI_EVENT_CHIP_SENT) {
            if (s_exposed) {
                s_exposed = msc_claim_from_host() != ESP_OK;
            } else {
                s_exposed = msc_release_to_host() == ESP_OK;
            }
        }
        /*
         * The footer names the control; the page already says what the action
         * does, and which way round it is. Restating "enter" there was wrong
         * on every board without a keyboard.
         */
        ui_page_usb_storage(&page, title, footer, s_exposed);
        break;

    case APP_MODE_LINK_NOVABOOT: {
        ui_novaboot_t ow;
        novaboot_gather(&ow);
        ui_page_novaboot(&page, title, footer, &ow);
        break;
    }

    case APP_MODE_DIAGNOSTICS: {
        /* Redrawn every call: the counters change on their own, and a screen
         * that only updates on input is indistinguishable from one that has
         * stopped. */
        const link_source_t *src = link_source_active();
        ui_diag_t d = {
            .caps       = s_shell.caps,
#if defined(GBAGATE_QEMU)
            /* The emulator image: the panel is a framebuffer streamed out of a
             * UART, the link port the UART bridge, the keys a UART too. */
            .stand_in   = HW_CAP_DISPLAY | HW_CAP_LINK_PORT,
            .input      = "UART keys",
            .input_stand_in = true,
#elif BOARD_HAS_TOUCH
            /* On-screen keys, standing in for buttons until the UI is made
             * for touch (doc/CARRIER.md). */
            .input      = "touch keys",
            .input_stand_in = true,
#else
            .input      = input_mode_name((input_mode_t)s_settings.input_mode),
#endif
            .link_via   = src ? src->name : NULL,
            .link_via_stand_in = src && strcmp(src->name, "phy") != 0,
            .linked     = chipgate_connected(&s_gate),
            .transfers  = s_transfers,
            .chips_sent = s_chips_sent,
            .gate_id    = s_gate.gate_id,
            .ui_dropped = tasks_ui_events_dropped(),
        };
#if defined(GBAGATE_UART_BRIDGE)
        /* The server tunnel is a UART too (port/esp32s3/mmo_uart_esp32s3.c). */
        d.stand_in |= HW_CAP_SERVER;
#endif
        ui_page_diagnostics(&page, title, footer, &d);
        break;
    }

    case APP_MODE_SELFTEST: {
        ui_selftest_t t = {
            .linked    = chipgate_connected(&s_gate),
            .transfers = s_transfers,
            .sent      = s_selftest_sent,
        };
        ui_page_selftest(&page, title, footer, &t);
        break;
    }

    case APP_MODE_SETTINGS:
    default:
        /* Settings has its own renderer: it is a list, not a page of facts. */
        break;
    }

    uint16_t *fb = st7735_framebuffer();
    if (!fb) {
        return;
    }
    ui_canvas_t canvas = { fb, UI_SCREEN_W, UI_SCREEN_H };
    ui_render_page(&canvas, &page);
    st7735_mark_all_dirty();
    st7735_flush();
}

static void render_rom_browser(void)
{
    uint16_t *fb = st7735_framebuffer();
    if (!fb) {
        return;
    }
    ui_canvas_t canvas = { fb, UI_SCREEN_W, UI_SCREEN_H };

    /* Mid-transfer the list is meaningless; show progress instead. */
    if (s_send_status[0]) {
        const rom_entry_t *e = romview_current(&s_roms);
        char foot[UI_PAGE_TEXT];
        ui_keys_t keys = page_keys();
        ui_keys_hint(foot, sizeof foot, &keys, NULL);
        ui_render_progress(&canvas, "Send Program", e ? e->name : "",
                           s_send_status, s_send_advice, s_send_pct, foot);
        st7735_mark_all_dirty();
        st7735_flush();
        return;
    }

    if (romview_count(&s_roms) == 0) {
        ui_render_notice(&canvas, "Send Program", romview_empty_text(&s_roms));
        st7735_mark_all_dirty();
        st7735_flush();
        return;
    }

    ui_keys_t keys = page_keys();
    ui_render_menu(&canvas, "Send Program", romview_label, &s_roms,
                   romview_count(&s_roms), (uint8_t)s_roms.cursor,
                   /* romview's hint explains why a rom cannot be sent, which
                    * is about the file rather than the buttons. */
                   romview_hint(&s_roms, &keys));
    st7735_mark_all_dirty();
    st7735_flush();
}

/* Labels for ui_render_menu(), which is independent of ui_shell. */
static const char *shell_label(void *ctx, uint8_t index) {
    (void)ctx;
    return shell_label_at(&s_shell, index);
}

static void render_shell(void)
{
    uint16_t *fb = st7735_framebuffer();
    if (!fb) {
        /* Once, not every frame: 60 identical lines a second buries the log
         * that would otherwise explain the black panel. */
        static bool moaned;
        if (!moaned) {
            moaned = true;
            ESP_LOGE(TAG, "no framebuffer -- st7735_init() did not succeed, "
                          "so nothing can be drawn");
        }
        return;
    }
    ui_canvas_t canvas = { fb, UI_SCREEN_W, UI_SCREEN_H };

    const char *title = shell_screen_title(&s_shell);

    /*
     * A mode that refused to start says so here. Without it, being bounced
     * straight back to the menu is indistinguishable from a button press that
     * did nothing -- and "the gate never appears" with no explanation is the
     * bug report nobody can act on.
     */
    (void)screen_controls(CTRLS_LIST);
    ui_keys_t keys = ui_keys_for((int)s_settings.input_mode);
    char open[24], back[24], foot[48];
    ui_key_verb(open, sizeof open, keys.confirm,
                s_shell.screen == SHELL_SCREEN_MODES ? "open" : "pick");
    if (s_last_refusal != APP_DISPATCH_OK) {
        /* Why the mode just chosen did not start; the mode's page says more. */
        ui_footer_join(foot, sizeof foot, app_dispatch_status_name(s_last_refusal), NULL);
    } else if (s_shell.screen != SHELL_SCREEN_MODES) {
        ui_key_verb(back, sizeof back, keys.back, "back");
        ui_footer_join(foot, sizeof foot, open, back);
    } else {
        /* The top: nothing to go back to, so the image's name instead. */
        ui_footer_join(foot, sizeof foot, open, GBAGATE_VARIANT_NAME);
    }

    ui_render_menu(&canvas, title, shell_label, NULL,
                   shell_item_count(&s_shell), shell_cursor(&s_shell), foot);
    st7735_mark_all_dirty();
    st7735_flush();
}

/*
 * Leave the running mode.
 *
 * The dispatcher follows the shell rather than requiring the caller to pair an
 * enter with an exit, so moving the screen off SHELL_SCREEN_RUNNING is what
 * tears the mode down. That is the whole reason the exit handlers exist: the
 * claim-back, the settings flush and the chip cancel used to be written out at
 * each Back keypress, and every path that was not a Back keypress skipped them.
 */
static void leave_mode(void)
{
    shell_back(&s_shell);
    app_dispatch_from_shell(&s_dispatch, &s_shell);
    /* Deferred writes -- an applet's favourites among them -- go now that the
     * mode has let go of the link. Nothing is written unless something
     * changed. */
    settings_flush();
    render_shell();
}

/* ---- applets ------------------------------------------------------------ */

/*
 * What applets get from the device. now_ms and the hint are refreshed before
 * each frame; the game is filled in by the dispatcher's adapter on entry.
 */
static applet_env_t s_applet_env;

static bool applet_open_db(cg_game_t game, chipdb_t *db) {
#if defined(GBAGATE_HAS_CHIPDB)
    for (unsigned i = 0; i < DB_COUNT; i++) {
        /* BN6 JP has no database of its own; it shares the US one, as the
         * Battle Chip mode does. */
        cg_game_t want = game == CG_GAME_BN6_JP ? CG_GAME_BN6_US : game;
        if (k_databases[i].game == want) {
            return chipdb_open(db, k_databases[i].start,
                               (size_t)(k_databases[i].end - k_databases[i].start));
        }
    }
#else
    (void)game; (void)db;
#endif
    return false;
}

/* A chip's name in a game, for Read Chip. NULL when unknown. The databases
 * are in flash, so the name pointer outlives the chipdb_t. */
static const char *chip_name_for(cg_game_t game, uint16_t id)
{
    chipdb_t db;
    if (id == CG_CHIP_NONE || !applet_open_db(game, &db)) {
        return NULL;
    }
    uint16_t slot = chipdb_slot_for_id(&db, id);
    return slot == CHIPDB_NO_RECORD ? NULL : chipdb_name(&db, slot);
}

/* ---- what applets get from the device: the gate, the reader ----------- */

static bool svc_gate_start(cg_game_t game) {
    if (!link_source_active()) {
        return false;            /* no link port in this image */
    }
    s_selftest = false;
    chipgate_init(&s_gate, game);
    snprintf(s_status, sizeof s_status, "WAITING");
    return true;
}

static void svc_gate_stop(void) {
    if (chipgate_busy(&s_gate)) {
        chipgate_clear(&s_gate);
    }
}

static bool svc_gate_send(uint16_t wire_id) {
    return gate_send_chip(wire_id);
}

/* A chip staged against a link that never completes leaves the gate BUSY
 * with no way for the user to clear it; Back clears it. */
static bool svc_gate_cancel(void) {
    if (!chipgate_busy(&s_gate)) {
        return false;
    }
    chipgate_clear(&s_gate);
    return true;
}

static bool svc_gate_linked(void) { return chipgate_connected(&s_gate); }

/* The chip in a reader slot, or CG_CHIP_NONE. Read Chip used to be its own
 * mode for this; it is the Battle Chip applet's reader now. */
static uint16_t svc_read_chip(void) {
    bool adv = false, beast = false;
    if (!chip_reader_detect(&adv, &beast) || !(adv || beast)) {
        return CG_CHIP_NONE;
    }
    return gate_scan_chip(adv, beast);
}

static void svc_favorites_changed(void) { settings_touch(); }

/* ---- files on the microSD card, for applets (applet.h) -----------------
 * Paths are from the card's root; the card is FAT with long names, mounted
 * at /sd (port/esp32s3/sd_esp32s3.c). Every call checks it is still there. */
#define CARD_ROOT "/sd"

static bool card_path(char *out, size_t cap, const char *path) {
    if (!sd_mounted() || !path || strstr(path, "..")) return false;
    return snprintf(out, cap, CARD_ROOT "/%s", path) < (int)cap;
}

static long svc_file_size(const char *path) {
    char p[160];
    struct stat st;
    if (!card_path(p, sizeof p, path) || stat(p, &st) != 0 || !S_ISREG(st.st_mode)) return -1;
    return (long)st.st_size;
}

static long svc_file_read(const char *path, uint32_t off, void *buf, size_t n) {
    char p[160];
    if (!card_path(p, sizeof p, path)) return -1;
    FILE *f = fopen(p, "rb");
    if (!f) return -1;
    long got = -1;
    if (fseek(f, (long)off, SEEK_SET) == 0) got = (long)fread(buf, 1, n, f);
    fclose(f);
    return got;
}

static bool svc_file_write(const char *path, uint32_t off, const void *buf, size_t n) {
    char p[160];
    if (!card_path(p, sizeof p, path)) return false;
    char *slash = strrchr(p, '/');
    if (slash && slash > p + sizeof CARD_ROOT - 1) {          /* its directory, if new */
        *slash = '\0';
        mkdir(p, 0775);
        *slash = '/';
    }
    FILE *f = fopen(p, off ? "r+b" : "wb");
    if (!f) return false;
    bool ok = fseek(f, (long)off, SEEK_SET) == 0 && fwrite(buf, 1, n, f) == n;
    ok = fclose(f) == 0 && ok;                               /* FAT writes on close */
    return ok;
}

static int name_order(const void *a, const void *b) { return strcmp(a, b); }

static size_t svc_file_list(const char *dir, const char *suffix, char names[][APPLET_FILE_NAME], size_t max) {
    char p[160];
    if (!card_path(p, sizeof p, dir)) return 0;
    DIR *d = opendir(p);
    if (!d) return 0;
    const size_t sl = strlen(suffix);
    size_t n = 0;
    for (struct dirent *e; n < max && (e = readdir(d)) != NULL;) {
        const size_t l = strlen(e->d_name);
        if (l < APPLET_FILE_NAME && l >= sl && strcasecmp(e->d_name + l - sl, suffix) == 0)
            memcpy(names[n++], e->d_name, l + 1);
    }
    closedir(d);
    qsort(names, n, APPLET_FILE_NAME, name_order);
    return n;
}

/* ---- the memory agent (rom/agent.c, src/mbagent.h) ----------------------
 *
 * Sent like any program, but carried in the firmware: its logo is borrowed
 * from the first playable program on the drive (rom_borrow_logo), since
 * Nintendo's bytes cannot ship. The link port is held from the send until
 * agent_stop(), so the agent's words are never mistaken for a game's.
 */
#include "gbagent_image.h"

static mba_client_t s_agent;
static bool         s_agent_up;     /* the agent answered PING  */
static bool         s_agent_port;   /* the SPI is ours          */

static void agent_wait(void *ctx, uint32_t us) {
    (void)ctx;
    if (us >= 2000) {
        vTaskDelay(pdMS_TO_TICKS((us + 999) / 1000));
    } else if (us) {
        esp_rom_delay_us(us);
    }
}

static void svc_agent_stop(void) {
    if (s_agent_port) {
        mb_spi_release();
    }
    s_agent_port = false;
    s_agent_up = false;
}

static const char *svc_agent_start(void) {
    static uint8_t image[4096];
    mb_xfer_fn xfer_fn = mb_spi_transfer();
    if (!xfer_fn) {
        return "this board can't send";
    }
    if (gbagent_image_len > sizeof image) {
        return "agent image too large";
    }
    memcpy(image, gbagent_image, gbagent_image_len);

    /* A logo, from a program the user owns. */
    const rom_io_t *io = storage_io();
    if (io && s_cat.count == 0) {
        storage_rescan(&s_cat);
    }
    bool logo = false;
    for (uint16_t i = 0; io && i < s_cat.count && !logo; i++) {
        uint8_t head[0xC0];
        if (s_cat.entries[i].status == ROM_OK &&
            io->read_head(NULL, s_cat.entries[i].name, head, sizeof head)) {
            logo = rom_borrow_logo(image, gbagent_image_len, head, sizeof head);
        }
    }
    if (!logo) {
        return "put a program on the drive";   /* its logo is needed */
    }

    svc_agent_stop();
    if (mb_spi_acquire() != ESP_OK) {
        return "link port busy";
    }
    s_agent_port = true;
    mb_session_t mb;
    mb_init(&mb, xfer_fn, NULL);
    mb_result_t r = mb_send(&mb, image, gbagent_image_len);
    if (r != MB_OK) {
        const char *advice;
        const char *why = ui_send_result_text((int)r, &advice);
        svc_agent_stop();
        return why;
    }
    /* The agent copies its loop to IWRAM and arms the link within a few
     * milliseconds of starting; give it half a second. */
    mba_init(&s_agent, xfer_fn, agent_wait, NULL);
    mba_set_ready(&s_agent, mb_spi_ready_probe());   /* GBATEK's SI handshake */
    for (int tries = 0; tries < 20 && !s_agent_up; tries++) {
        s_agent_up = mba_ping(&s_agent) == MBA_OK;
        if (!s_agent_up) vTaskDelay(pdMS_TO_TICKS(25));
    }
    if (!s_agent_up) {
        svc_agent_stop();
        return "the agent did not answer";
    }
    ESP_LOGI(TAG, "memory agent v%lu, free from 0x%08lx", (unsigned long)s_agent.version,
             (unsigned long)s_agent.free_start);
    return NULL;
}

static mba_client_t *svc_agent(void) {
    return s_agent_up ? &s_agent : NULL;
}

static void render_applet(const ui_event_t *e, bool have_event)
{
    s_applet_env.now_ms = (uint32_t)(esp_timer_get_time() / 1000);
    const applet_t *a = applet_for_mode(s_shell.chosen_mode);
    static char hint[UI_PAGE_TEXT];
    /* The applet's own controls decide the long presses (sort is a hold on
     * A on a two-switch board); a page applet gets confirm and back. */
    (void)screen_controls(a && a->controls ? a->controls : CTRLS_PAGE);
    ui_keys_t keys = ui_keys_for((int)s_settings.input_mode);
    ui_keys_hint(hint, sizeof hint, &keys, NULL);
    s_applet_env.hint    = hint;
    s_applet_env.confirm = keys.confirm;

    if (have_event && e) {
        app_mode_t m = s_shell.chosen_mode;
        switch (e->type) {
        case UI_EVENT_ENCODER:
            applet_input_to(m, APPLET_IN_MOVE, e->a);
            break;
        case UI_EVENT_CHIP_SENT:
            applet_input_to(m, APPLET_IN_CONFIRM, 0);
            break;
        case UI_EVENT_TAB:
            applet_input_to(m, APPLET_IN_TAB, e->a);
            break;
        case UI_EVENT_MARK:
            applet_input_to(m, APPLET_IN_MARK, 0);
            break;
        case UI_EVENT_MENU:
            applet_input_to(m, APPLET_IN_MENU, 0);
            break;
        case UI_EVENT_CHIP_OUT:
            /* Back is the applet's first, so it can cancel something of its
             * own; one it does not use leaves. */
            if (!applet_input_to(m, APPLET_IN_BACK, 0)) {
                leave_mode();
                return;
            }
            break;
        default:
            break;
        }
    }

    uint16_t *fb = st7735_framebuffer();
    if (!fb) {
        return;
    }
    ui_canvas_t canvas = { fb, UI_SCREEN_W, UI_SCREEN_H };
    /* Every frame: an applet may animate, and its tick() runs regardless. */
    applet_render(a, &s_applet_env, &canvas);
    st7735_mark_all_dirty();
    st7735_flush();
}

void ui_service(const ui_event_t *e, bool have_event) {
    if (!s_shell_ready) {
        /*
         * Nothing has called gate_shell_start(), so there is no interface to
         * draw. Returning here leaves the panel showing whatever the
         * framebuffer was initialised to -- black -- and a black screen is
         * indistinguishable from a dead display, a dead UART, a dead task or a
         * wrong QEMU serial mapping. Say which it is instead.
         */
        uint16_t *fb = st7735_framebuffer();
        if (!fb) {
            return;
        }
        ui_canvas_t canvas = { fb, UI_SCREEN_W, UI_SCREEN_H };
        ui_render_no_interface(&canvas);
        st7735_mark_all_dirty();
        st7735_flush();
        return;
    }

    /* ---- the shell, while a mode has not been chosen ---- */
    if (s_shell.screen != SHELL_SCREEN_RUNNING) {
        bool changed = !have_event;   /* first call paints */
        if (have_event && e) {
            switch (e->type) {
            case UI_EVENT_ENCODER:
                shell_move(&s_shell, e->a);
                s_last_refusal = APP_DISPATCH_OK;  /* stale reason, clear it */
                changed = true;
                break;
            case UI_EVENT_CHIP_SENT:      /* the encoder button */
                if (shell_select(&s_shell)) {
                    /*
                     * The join that was missing. The shell is the source of
                     * truth and dispatch follows it, so the game is taken from
                     * the shell rather than passed alongside -- has_game is
                     * authoritative and the cg_game_t beside it means nothing
                     * without it, which is the stale-identity guard
                     * app_modes.h describes.
                     */
                    app_dispatch_status_t st =
                        app_dispatch_from_shell(&s_dispatch, &s_shell);
                    if (st != APP_DISPATCH_OK) {
                        /*
                         * Refused. Do not sit on a running screen with nothing
                         * behind it: go back to where it was chosen and let
                         * the footer say why.
                         */
                        s_last_refusal = st;
                        shell_back(&s_shell);
                    } else {
                        s_last_refusal = APP_DISPATCH_OK;
                    }
                }
                changed = true;
                break;
            case UI_EVENT_CHIP_OUT:       /* back */
                shell_back(&s_shell);
                changed = true;
                break;
            default:
                break;
            }
        }
        if (changed && s_shell.screen != SHELL_SCREEN_RUNNING) {
            render_shell();
        } else if (s_shell.screen == SHELL_SCREEN_RUNNING) {
            ui_service(NULL, false);   /* paint the mode we just entered */
        }
        return;
    }

    /* ---- a mode is running ---- */

    /*
     * Service it before drawing. Only the link modes use this today -- it is
     * what finally calls bridge_ping(), so the round-trip time on their screen
     * is a measurement rather than the zero it has always shown.
     */
    app_dispatch_tick(&s_dispatch);

    app_route_t route = app_mode_route(s_shell.chosen_mode);

    /* A mode that did not start says why, whatever its screen would be. */
    if (!app_dispatch_running(&s_dispatch) || route == APP_ROUTE_NONE) {
        if (have_event && e && e->type == UI_EVENT_CHIP_OUT) {
            leave_mode();
            return;
        }
        render_mode_screen();
        return;
    }

    switch (route) {
    case APP_ROUTE_PAGE:
    case APP_ROUTE_SETTINGS:
        /* The claim-back and the settings flush that used to be written out
         * here are now this mode's exit handler, so they also run when the
         * mode is left any other way. */
        if (have_event && e && e->type == UI_EVENT_CHIP_OUT) {
            leave_mode();
            return;
        }
        if (route == APP_ROUTE_SETTINGS) {
            render_settings(e, have_event);
        } else if (s_shell.chosen_mode == APP_MODE_PRINTER) {
            render_printer(e, have_event);
        } else {
            render_simple_mode(e, have_event);
        }
        return;

    case APP_ROUTE_ROMS:
        if (have_event && e) {
            switch (e->type) {
            case UI_EVENT_ENCODER:
                romview_move(&s_roms, e->a);
                break;
            case UI_EVENT_CHIP_SENT:
                send_program();
                break;
            case UI_EVENT_CHIP_OUT:
                leave_mode();
                return;
            default:
                break;
            }
        }
        render_rom_browser();
        return;

    case APP_ROUTE_APPLET:
        render_applet(e, have_event);
        return;

    default:
        render_mode_screen();
        return;
    }
}

/* Called when the shell hands control to a mode. */
void gate_enter_mode(app_mode_t mode, cg_game_t game) {
    switch (mode) {
    case APP_MODE_MULTIBOOT: {
        /*
         * Rescan on entry rather than caching: the drive changes underneath us
         * every time a PC writes to it, and a stale list offers files that are
         * no longer there.
         */
        romview_state_t st = ROMVIEW_NO_STORAGE;
        if (!storage_available()) {
            st = ROMVIEW_HOST_OWNS;
        } else if (storage_rescan(&s_cat)) {
            st = ROMVIEW_OK;
        }
        romview_init(&s_roms);
        romview_set(&s_roms, &s_cat, st);
        s_send_status[0] = '\0';
        s_send_pct = 0;
        break;
    }

    case APP_MODE_SELFTEST:
        /* The gate answers exactly as in normal operation; the tester ROM on
         * the other end does the checking. The only difference is that this
         * mode sends its own chips, so the run needs no one at the keyboard. */
        chipgate_init(&s_gate, game);
        s_selftest       = true;
        s_selftest_sent  = 0;
        s_selftest_ready = 0;
        s_transfers     = 0;
        snprintf(s_status, sizeof s_status, "SELF TEST");
        break;
    default:
        snprintf(s_status, sizeof s_status, "%s", shell_mode_name(mode));
        break;
    }
}

/*
 * Push the stored calibration into the panel.
 *
 * The offsets were being loaded and then ignored: st7735_set_offset() existed
 * and nothing called it, so a device calibrated once came back at defaults and
 * the setting looked like it had not saved. Applying it is what makes the
 * whole persistence path mean anything.
 */
void gate_apply_display_settings(void) {
    /* The palette is ours to apply, panel or not; QEMU's framebuffer too. */
    ui_theme_set((ui_theme_id_t)s_settings.theme);
#if !defined(GBAGATE_QEMU)
    extern void st7735_set_offset(uint8_t colstart, uint8_t rowstart);
    extern void st7735_set_bgr(bool bgr);
    st7735_set_offset(s_settings.colstart, s_settings.rowstart);
    st7735_set_bgr(s_settings.bgr);
#endif
}

void gate_settings_start(void) {
    if (settings_load(&s_settings, nvs_settings_io(), NULL)) {
        ESP_LOGI(TAG, "settings loaded: offsets %u,%u %s",
                 s_settings.colstart, s_settings.rowstart,
                 s_settings.bgr ? "BGR" : "RGB");
#if !defined(GBAGATE_QEMU)
        gate_apply_display_settings();
#endif
    } else {
        /* Not an error. A new device has nothing stored, and the defaults are
         * the ones most 128x128 modules want. */
        ESP_LOGI(TAG, "no stored settings; using defaults");
    }
    ui_theme_set((ui_theme_id_t)s_settings.theme);
    s_settings_dirty = false;
    uiset_init(&s_setedit, &s_settings);
#if BOARD_HAS_TOUCH
    /* The ILI9341 has no glass offsets (they are the ST7735's), and touch is
     * the only input: two fields that would do nothing, so not offered. */
    uiset_hide(&s_setedit, (1u << SETFIELD_COLSTART) | (1u << SETFIELD_ROWSTART) |
                           (1u << SETFIELD_INPUT));
#endif
}

int gate_input_mode(void) { return (int)s_settings.input_mode; }

/*
 * The mode input actually started in. A board without an encoder runs its
 * switches even when "encoder" is saved; Settings shows what is in use, not
 * what was asked for, and the footers name the right keys.
 */
void gate_note_input_mode(int actual) {
    if (actual < 0) {
        return;
    }
    if (actual != (int)s_settings.input_mode) {
        s_settings.input_mode = (uint8_t)actual;
    }
    s_applied_input = (uint8_t)actual;
}

/* Settings changed the input mode: apply it now. Weak, for the QEMU image,
 * whose keyboard has no pins to rewire. */
__attribute__((weak)) int input_hw_set_mode(int mode) { return mode; }

const settings_t *gate_settings(void) { return &s_settings; }

/* ---- mode handler table ------------------------------------------------- */
/*
 * The seam app_modes.c was written for and nothing ever bound. Until now
 * s_dispatch was zero-initialised -- no handlers, count 0 -- so every
 * app_dispatch_from_shell() returned NO_HANDLER, gate_enter_mode() was never
 * reached, and picking any mode bounced straight back to the menu with the
 * s_last_refusal footer reading "no handler". PROJECT_STATUS.md calls this out
 * as "designed but not built".
 *
 * Each entry maps a menu mode to the setup, teardown and per-iteration work its
 * subsystem needs. enter() runs when the shell reaches SHELL_SCREEN_RUNNING;
 * exit() runs when it leaves by any route -- Back, a swap, a reset -- so the
 * USB reclaim, the settings flush and the chip cancel happen on every exit path
 * rather than only on the Back key.
 */

static bool mode_enter_multiboot(void *ctx, cg_game_t game, bool has_game) {
    (void)ctx; (void)game; (void)has_game;
    /* No game applies to Send Program; the rescan and browser reset live in
     * gate_enter_mode. An empty drive is reported by the browser, not refused. */
    gate_enter_mode(APP_MODE_MULTIBOOT, CG_GAME_BN6_US);
    return true;
}

static void mode_exit_multiboot(void *ctx) {
    (void)ctx;
    s_send_status[0] = '\0';
    s_send_pct       = 0;
}

static bool mode_enter_usb_storage(void *ctx, cg_game_t game, bool has_game) {
    (void)ctx; (void)game; (void)has_game;
    s_exposed = false;   /* we own the volume on entry */
    return true;
}

static void mode_exit_usb_storage(void *ctx) {
    (void)ctx;
    /*
     * Reclaim the volume so the catalogue never reads a drive the host owns.
     * Leaving the mode is the deliberate "take it back" the screen describes;
     * inferring release from host activity is what corrupts a FAT volume.
     */
    if (s_exposed) {
        msc_claim_from_host();
        s_exposed = false;
    }
}

static bool mode_enter_selftest(void *ctx, cg_game_t game, bool has_game) {
    (void)ctx; (void)has_game;
    gate_enter_mode(APP_MODE_SELFTEST, game);
    return true;
}

static void mode_exit_selftest(void *ctx) {
    (void)ctx;
    s_selftest = false;   /* stop the automatic chip sends */
}

/* ---- Link: Online ------------------------------------------------------------ */

static bool s_online;          /* the mode is up                       */

/* How many GBAs answer on this board's own cable, or -1 while nothing can
 * probe it: the four-player PHY (doc/MULTIPLAY.md) supplies it. */
int gblink_cable_gbas(void);
__attribute__((weak)) int gblink_cable_gbas(void) { return -1; }

/* The last count the chain gave: while a link has the port it cannot be
 * probed (-1), and the count from just before still holds. */
static int s_local_found = -1;
static int local_found(void) {
    const int n = gblink_cable_gbas();
    if (n >= 0) s_local_found = n;
    return s_local_found;
}
static bool s_celio_started;   /* ... and the client has been started  */

static void online_gather(ui_online_t *o) {
    memset(o, 0, sizeof *o);
#if defined(GBAGATE_QEMU)
    o->net = UI_NET_NONE;      /* the emulated board has no radio */
#else
    static net_view_t nv;
    static gblink_celio_view_t cv;
    if (!(s_shell.caps & HW_CAP_WIFI)) {
        return;
    }
    net_view(&nv);
    gblink_celio_view(&cv);
    static const ui_net_t map[] = {
        [NET_OFF] = UI_NET_JOINING, [NET_SETUP] = UI_NET_SETUP, [NET_JOINING] = UI_NET_JOINING,
        [NET_UP] = UI_NET_UP, [NET_FAILED] = UI_NET_FAILED,
    };
    o->net         = map[nv.state];
    o->ssid        = nv.ssid;
    o->ip          = nv.ip[0] ? nv.ip : NULL;
    o->hotspot     = nv.hotspot[0] ? nv.hotspot : NULL;
    o->celio       = s_celio_started ? cv.state : CELIO_CONNECTING;
    o->session     = cv.session[0] ? cv.session : NULL;
    o->error       = cv.error;
    o->link_status = cv.link_status;
    o->has_stats   = cv.state == CELIO_LINKED;
    o->up          = cv.up;
    o->down        = cv.down;
    o->resent      = cv.resent;
    o->lost        = cv.lost + cv.given_up;
    o->max_rtt_ms  = cv.max_rtt_ms;
    o->local_found   = local_found();
    o->local_players = s_local_players;
    o->players       = s_players;
    o->row           = s_online_row;
#endif
}

#if !defined(GBAGATE_QEMU)
/* The settings as the rules see them (src/ui_screens.h). */
static ui_online_t online_settings(void) {
    ui_online_t on = { 0 };
    on.players = s_players;
    on.local_players = s_local_players;
    on.local_found = local_found();
    return on;
}

static void online_begin(void) {
    const ui_online_t on = online_settings();
    if (!ui_online_ready(&on)) {
        return;               /* not every GBA set is on the chain: the page says so */
    }
    char session[40];
    net_session(session, sizeof session);
    if (ui_online_multi(&on)) {
        /* a Multi-Play link: src/mp_online.c, the relay on the cable */
        gblink_celio_start_multi(session, (uint8_t)s_players, (uint8_t)s_local_players);
    } else {
        gblink_celio_start(session);
    }
    s_celio_started = true;
}
#endif

/* The local players changed before the link: the session starts again. */
static void online_restart(void) {
#if !defined(GBAGATE_QEMU)
    if (s_celio_started) {
        gblink_celio_stop();
        s_celio_started = false;
        online_begin();       /* now, or from the tick once it can */
    }
#endif
}

/* Confirm on a failed or finished session: start a new one. */
static void online_retry(void) {
#if !defined(GBAGATE_QEMU)
    gblink_celio_view_t cv;
    gblink_celio_view(&cv);
    if (s_celio_started && (cv.state == CELIO_FAILED || cv.state == CELIO_CLOSED)) {
        gblink_celio_stop();
        s_celio_started = false;
        online_begin();
    }
#endif
}

/*
 * NovaBoot's multiboot image is a user-built artifact, not embedded in the
 * firmware. Put it on the active storage volume at novaboot/novaboot.mb.
 * Its logo area is intentionally blank in the repository; borrow the logo
 * from another valid user-owned GBA program, just as Send Program does.
 */
#define NOVABOOT_IMAGE_PATH "novaboot/novaboot.mb"

static bool novaboot_send_image(void) {
#if defined(GBAGATE_MODEL_GBA_TEST)
    /* The test GBA is attached through UART1, not the multiboot SPI pins. */
    ESP_LOGI(TAG, "novaboot: model GBA supplied over UART; SPI multiboot bypassed");
    return true;
#elif defined(GBAGATE_QEMU)
    /* QEMU tests install the model GBA's multiboot state directly. */
    return true;
#else
    mb_xfer_fn xfer_fn = mb_spi_transfer();
    if (!xfer_fn) {
        ESP_LOGE(TAG, "novaboot: multiboot SPI is unavailable on this image");
        return false;
    }

    const rom_io_t *io = storage_io();
    if (!io || !io->read_all || !io->read_head || !storage_rescan(&s_cat)) {
        ESP_LOGE(TAG, "novaboot: no app-owned storage volume to read the image");
        return false;
    }

    uint8_t *image = heap_caps_malloc(MB_MAX_SIZE, MALLOC_CAP_SPIRAM);
    if (!image) {
        image = heap_caps_malloc(MB_MAX_SIZE, MALLOC_CAP_8BIT);
    }
    if (!image) {
        ESP_LOGE(TAG, "novaboot: no memory for the %u-byte multiboot staging buffer",
                 (unsigned)MB_MAX_SIZE);
        return false;
    }

    uint32_t length = 0;
    if (!io->read_all(NULL, NOVABOOT_IMAGE_PATH, image, MB_MAX_SIZE, &length)) {
        ESP_LOGE(TAG, "novaboot: cannot read %s", NOVABOOT_IMAGE_PATH);
        heap_caps_free(image);
        return false;
    }
    rom_status_t status = rom_validate(image, MB_HEADER, length);
    if (status != ROM_OK) {
        ESP_LOGE(TAG, "novaboot: %s is not a usable multiboot image: %s",
                 NOVABOOT_IMAGE_PATH, rom_status_name(status));
        heap_caps_free(image);
        return false;
    }

    uint32_t effective = rom_effective_size(image, length);
    if (effective < MB_MIN_SIZE || effective > MB_MAX_SIZE ||
        mb_padded_size(effective) > MB_MAX_SIZE) {
        ESP_LOGE(TAG, "novaboot: effective image size %lu is outside the multiboot limit",
                 (unsigned long)effective);
        heap_caps_free(image);
        return false;
    }
    if (effective > length) {
        memset(image + length, 0, effective - length);
    }

    bool logo = false;
    for (uint16_t i = 0; i < s_cat.count && !logo; i++) {
        uint8_t donor[MB_HEADER];
        if (s_cat.entries[i].status == ROM_OK &&
            io->read_head(NULL, s_cat.entries[i].name, donor, sizeof donor)) {
            logo = rom_borrow_logo(image, effective, donor, sizeof donor);
        }
    }
    if (!logo) {
        ESP_LOGE(TAG, "novaboot: no valid user-owned GBA program supplies a logo; add a .gba or .mb file");
        heap_caps_free(image);
        return false;
    }
    status = rom_validate(image, MB_HEADER, effective);
    if (status != ROM_OK) {
        ESP_LOGE(TAG, "novaboot: prepared image header is invalid: %s", rom_status_name(status));
        heap_caps_free(image);
        return false;
    }

    esp_err_t err = mb_spi_acquire();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "novaboot: multiboot link port is busy: %s", esp_err_to_name(err));
        heap_caps_free(image);
        return false;
    }

    mb_session_t mb;
    mb_init(&mb, xfer_fn, NULL);
    mb.progress = send_progress;
    const mb_result_t result = mb_send(&mb, image, effective);
    mb_spi_release();
    heap_caps_free(image);

    ESP_LOGI(TAG, "novaboot: multiboot %s (%lu bytes, %lu words)",
             mb_result_name(result), (unsigned long)effective,
             (unsigned long)mb.words_sent);
    return result == MB_OK;
#endif
}

static bool mode_enter_novaboot(void *ctx, cg_game_t game, bool has_game) {
    (void)ctx; (void)game; (void)has_game;
    ESP_LOGI(TAG, "novaboot: entry requested");
    if (!s_mmo_lock) {
        s_mmo_lock = xSemaphoreCreateMutex();
        if (!s_mmo_lock) {
            ESP_LOGE(TAG, "novaboot: failed to allocate relay mutex");
            return false;
        }
    }
    if (!novaboot_send_image()) {
        ESP_LOGE(TAG, "novaboot: image send failed; mode not started");
        return false;
    }
    xSemaphoreTake(s_mmo_lock, portMAX_DELAY);
    mmo_relay_init(&s_mmo, mmo_send, NULL);    /* says hello to the server */
    s_mmo_cycles = 0;
    s_mmo_cycles_max = 0;
    s_mmo_stats_ms = 0;
    s_mmo_on = true;
    xSemaphoreGive(s_mmo_lock);
#if !defined(GBAGATE_QEMU) && !defined(GBAGATE_UART_BRIDGE)
    extern esp_err_t mmo_ws_start(void);
    if (mmo_ws_start() != ESP_OK) {
        s_mmo_on = false;
        ESP_LOGE(TAG, "novaboot: configured MMO WebSocket could not start");
        return false;
    }
#endif
    gba_link_gate_parent(NOVABOOT_LINK_PERIOD_US);
    ESP_LOGI(TAG, "novaboot: the agent's words to the server");
    return true;
}

static void mode_exit_novaboot(void *ctx) {
    (void)ctx;
    s_mmo_on = false;
#if !defined(GBAGATE_QEMU) && !defined(GBAGATE_UART_BRIDGE)
    extern bool mmo_ws_stop_wait(void);
    if (!mmo_ws_stop_wait()) {
        ESP_LOGE(TAG, "novaboot: MMO WebSocket did not stop cleanly");
    }
#endif
    gba_link_gate_parent(0);       /* the gate is a child again */
}

/* Every two seconds, the relay's counters on the console: what the scale
 * test (test/mgba/novaboot_scale.py) reads, and a bench log on a board.
 * The counts run on; max_queued and max_cycles are since the line before. */
static void mode_tick_novaboot(void *ctx) {
    (void)ctx;
    const uint32_t now = (uint32_t)(esp_timer_get_time() / 1000);
    if (!s_mmo_on || !s_mmo_lock || now - s_mmo_stats_ms < 2000) {
        return;
    }
    s_mmo_stats_ms = now;
    xSemaphoreTake(s_mmo_lock, portMAX_DELAY);
    int here = 0;
    for (int i = 0; i < MMO_MAX_PLAYERS; i++) {
        here += s_mmo.peer[i].shown;
    }
    const uint32_t words = s_mmo.words, commands = s_mmo.commands, overflows = s_mmo.overflows;
    const uint32_t bad = s_mmo.rx.bad, places = s_mmo.places;
    const int queued = mmo_relay_pending(&s_mmo), max_queued = s_mmo.max_queued;
    const uint64_t cycles = s_mmo_cycles;
    const uint32_t cycles_max = s_mmo_cycles_max;
    s_mmo.max_queued = 0;                   /* the high-water marks: per line */
    s_mmo_cycles_max = 0;
    xSemaphoreGive(s_mmo_lock);
    uint32_t net_in = 0, net_bad = 0;
    mmo_net_counts(&net_in, &net_bad);
    /* used only by the log, which a build can compile out */
    (void)here; (void)words; (void)commands; (void)overflows; (void)bad; (void)places;
    const uint32_t folded = s_mmo.folded;
    (void)queued; (void)max_queued; (void)cycles; (void)cycles_max; (void)net_in; (void)net_bad;
    (void)folded;
    ESP_LOGI(TAG, "novaboot stats: here %d words %lu commands %lu queued %d max_queued %d "
             "overflows %lu bad %lu places %lu relay_cycles %llu max_cycles %lu "
             "heap_free %lu heap_min %lu net_in %lu net_bad %lu folded %lu",
             here, (unsigned long)words, (unsigned long)commands, queued, max_queued,
             (unsigned long)overflows, (unsigned long)bad, (unsigned long)places,
             (unsigned long long)cycles, (unsigned long)cycles_max,
             (unsigned long)esp_get_free_heap_size(), (unsigned long)esp_get_minimum_free_heap_size(),
             (unsigned long)net_in, (unsigned long)net_bad, (unsigned long)folded);
}

static void novaboot_gather(ui_novaboot_t *o) {
    memset(o, 0, sizeof *o);
#if defined(GBAGATE_UART_BRIDGE)
    o->server = "UART";
    o->server_stand_in = true;
#elif !defined(GBAGATE_QEMU)
    o->server = "Wi-Fi";
    o->server_stand_in = false;
#else
    o->server = "QEMU";
    o->server_stand_in = true;
#endif
    o->pid = -1;
    if (!s_mmo_lock) {
        return;
    }
    xSemaphoreTake(s_mmo_lock, portMAX_DELAY);
    o->pid = s_mmo.pid;
    o->agent = s_mmo.have_me;
    o->group = s_mmo.me.group;
    o->num = s_mmo.me.num;
    o->x = s_mmo.me.x;
    o->y = s_mmo.me.y;
    for (int i = 0; i < MMO_MAX_PLAYERS; i++) {
        o->here += s_mmo.peer[i].shown;
    }
    o->words = s_mmo.words;
    o->commands = s_mmo.commands;
    o->bad = s_mmo.rx.bad;
    o->queued = mmo_relay_pending(&s_mmo);
    xSemaphoreGive(s_mmo_lock);
}

static bool mode_enter_online(void *ctx, cg_game_t game, bool has_game) {
    (void)ctx; (void)game; (void)has_game;
    s_online = true;
    s_local_found = -1;
    s_local_players = ui_online_local_default(local_found());
    s_players = ui_online_players_default(s_local_players);
    s_online_row = UI_ONLINE_ROW_PLAYERS;
    s_celio_started = false;
#if !defined(GBAGATE_QEMU)
    if (s_shell.caps & HW_CAP_WIFI) {
        radio_mode_esp32s3_init();
        radio_mode_result_t result =
            radio_mode_esp32s3_select(RADIO_MODE_ONLINE);
        if (result != RADIO_MODE_OK) {
            ESP_LOGE(TAG, "Online radio start refused: %s",
                     radio_mode_result_name(result));
            s_online = false;
            return false;
        }
    }
#endif
    return true;           /* the page says what is missing */
}

static void mode_exit_online(void *ctx) {
    (void)ctx;
    s_online = false;
#if !defined(GBAGATE_QEMU)
    if (s_shell.caps & HW_CAP_WIFI) {
        radio_mode_result_t result =
            radio_mode_esp32s3_select(RADIO_MODE_OFF);
        if (result != RADIO_MODE_OK) {
            ESP_LOGE(TAG, "Online radio release failed: %s",
                     radio_mode_result_name(result));
        }
    }
#endif
    s_celio_started = false;
}

static void mode_tick_online(void *ctx) {
    (void)ctx;
#if !defined(GBAGATE_QEMU)
    net_view_t nv;
    net_view(&nv);
    if (!s_celio_started && nv.state == NET_UP) {
        online_begin();   /* WiFi first, then Celio */
    }
    gblink_celio_view_t cv;
    gblink_celio_view(&cv);
    if (cv.state == CELIO_LINKED) {
        net_clear_session();   /* a code joins once */
    }
#endif
}

static bool mode_enter_link(void *ctx, cg_game_t game, bool has_game) {
    (void)ctx; (void)game; (void)has_game;
#if defined(GBAGATE_QEMU)
    /* The bridge is created by tasks.c; a build without it cannot link. */
    return tasks_bridge() != NULL;
#else
    /* The page says why when there is no adapter: more use than a refusal. */
    return true;
#endif
}

/*
 * Link: Wireless is the GB-Link wireless cable on hardware. The word-level
 * bridge it used to run cannot keep a Gen 3 link alive (a relayed word arrives
 * after the slot it was for); GB-Link's packet relay can, and two boards play
 * Celio for each other. What it carries is the "air link" setting: a Gen 3
 * cable (mode 0x01), a Wireless Adapter (0x07: the Union Room, with the RFU
 * stream as the payload) or an Advance Wars link (0x04). Both boards must
 * agree; a board that hears a peer in another mode ignores it.
 */
static bool mode_enter_wireless(void *ctx, cg_game_t game, bool has_game) {
    (void)ctx; (void)game; (void)has_game;
#if defined(GBAGATE_QEMU)
    return tasks_bridge() != NULL;
#else
    uint8_t mode, variant;
    air_link_mode((air_link_t)s_settings.air_link, &mode, &variant);
    radio_mode_esp32s3_set_wireless(mode, variant);
    radio_mode_result_t result =
        radio_mode_esp32s3_select(RADIO_MODE_WIRELESS);
    if (result != RADIO_MODE_OK) {
        ESP_LOGE(TAG, "Wireless radio start refused: %s",
                 radio_mode_result_name(result));
        return false;
    }
    return true;
#endif
}

static void mode_exit_wireless(void *ctx) {
    (void)ctx;
#if !defined(GBAGATE_QEMU)
    radio_mode_result_t result =
        radio_mode_esp32s3_select(RADIO_MODE_OFF);
    if (result != RADIO_MODE_OK) {
        ESP_LOGE(TAG, "Wireless radio release failed: %s",
                 radio_mode_result_name(result));
    }
#endif
}

static void mode_tick_link(void *ctx) {
    (void)ctx;
    /*
     * The measurement behind the round-trip figure on the link screen. Nothing
     * else calls bridge_ping(), so without this tick rtt_us stays the zero it
     * initialised to and the screen cannot tell a usable link from a dead one.
     */
#if defined(GBAGATE_QEMU)
    link_bridge_t *b = tasks_bridge();
    if (b) {
        bridge_ping(b, (uint32_t)esp_timer_get_time());
    }
#endif
}

static bool mode_enter_settings(void *ctx, cg_game_t game, bool has_game) {
    (void)ctx; (void)game; (void)has_game;
    return true;
}

static void mode_exit_settings(void *ctx) {
    (void)ctx;
    settings_flush();   /* deferred save, flushed as the running screen is left */
}

/*
 * Infrared needs nothing set up: the page reads the transmitter's state, and
 * says "no IR fitted" when there is none -- more use than refusing a mode the
 * menu shows. It had no entry here, so choosing it was refused with "no
 * handler".
 */
static bool mode_enter_infrared(void *ctx, cg_game_t game, bool has_game) {
    (void)ctx; (void)game; (void)has_game;
    return true;
}

static bool mode_enter_diagnostics(void *ctx, cg_game_t game, bool has_game) {
    (void)ctx; (void)game; (void)has_game;
    return true;   /* reads live state only; nothing to set up or refuse */
}

static const app_mode_handler_t k_handlers[] = {
    { .mode = APP_MODE_LINK_USB, .enter = mode_enter_link, .exit = NULL, .tick = mode_tick_link },
    { .mode = APP_MODE_LINK_WIRELESS, .enter = mode_enter_wireless, .exit = mode_exit_wireless, .tick = mode_tick_link },
    { .mode = APP_MODE_LINK_ONLINE, .enter = mode_enter_online, .exit = mode_exit_online, .tick = mode_tick_online },
    { .mode = APP_MODE_LINK_NOVABOOT, .enter = mode_enter_novaboot, .exit = mode_exit_novaboot, .tick = mode_tick_novaboot },
    { .mode = APP_MODE_MULTIBOOT, .enter = mode_enter_multiboot, .exit = mode_exit_multiboot, .tick = NULL },
    { .mode = APP_MODE_USB_STORAGE, .enter = mode_enter_usb_storage, .exit = mode_exit_usb_storage, .tick = NULL },
    { .mode = APP_MODE_INFRARED, .enter = mode_enter_infrared, .exit = NULL, .tick = NULL },
    { .mode = APP_MODE_PRINTER, .enter = mode_enter_printer, .exit = mode_exit_printer, .tick = mode_tick_printer },
    { .mode = APP_MODE_SELFTEST, .enter = mode_enter_selftest, .exit = mode_exit_selftest, .tick = NULL },
    { .mode = APP_MODE_SETTINGS, .enter = mode_enter_settings, .exit = mode_exit_settings, .tick = NULL },
    { .mode = APP_MODE_DIAGNOSTICS, .enter = mode_enter_diagnostics, .exit = NULL, .tick = NULL },
};
#define HANDLER_COUNT (sizeof k_handlers / sizeof k_handlers[0])

/* Every built-in mode, exactly once each. A mode the menu lists without a
 * handler is refused with "no handler" -- how Infrared was shipped. */
_Static_assert(HANDLER_COUNT == APP_MODE_COUNT,
               "every built-in mode needs a handler in k_handlers");

/* The built-in handlers, then one per applet (src/applet.c). */
static app_mode_handler_t s_handlers[HANDLER_COUNT + APPLET_MAX];

void gate_shell_start(uint32_t caps) {
    shell_init(&s_shell, caps);
    /* The card's files first: an add-on applet is listed only when its file
     * is on the card (applet_t.needs_file), which the shell asks below. */
    s_applet_env.file_size  = svc_file_size;
    s_applet_env.file_read  = svc_file_read;
    s_applet_env.file_write = svc_file_write;
    s_applet_env.file_list  = svc_file_list;
    applet_bind_env(&s_applet_env);
    applet_add_to_shell(&s_shell);   /* applets/applets.def, after the modes */
    for (uint8_t i = 0; i < applet_count(); i++) {
        const applet_t *a = applet_at(i);
        if (a->needs_file) {
            ESP_LOGI(TAG, "%s: %s", a->name, svc_file_size(a->needs_file) >= 0
                     ? "on the card, in the menu" : "not on the card");
        }
    }
    /*
     * Bind the dispatcher to the handler table. caps is the same mask
     * shell_init() was given, which app_modes.h requires: the menu and the
     * dispatcher must agree about what each mode needs, or a mode lists but
     * refuses to start.
     */
    memcpy(s_handlers, k_handlers, sizeof k_handlers);
    size_t n = HANDLER_COUNT + applet_handlers(s_handlers + HANDLER_COUNT, APPLET_MAX);
    s_applet_env.caps   = caps;
    s_applet_env.open_db = applet_open_db;
    s_applet_env.random  = esp_random;
    if (caps & HW_CAP_LINK_PORT) {
        s_applet_env.gate_start  = svc_gate_start;
        s_applet_env.gate_stop   = svc_gate_stop;
        s_applet_env.gate_send   = svc_gate_send;
        s_applet_env.gate_cancel = svc_gate_cancel;
        s_applet_env.gate_linked = svc_gate_linked;
        s_applet_env.agent_start = svc_agent_start;
        s_applet_env.agent       = svc_agent;
        s_applet_env.agent_stop  = svc_agent_stop;
    }
    if (caps & HW_CAP_CHIP_READER) {
        s_applet_env.read_chip = svc_read_chip;
    }
    s_applet_env.favorites         = s_settings.favorites;
    s_applet_env.favorites_len     = sizeof s_settings.favorites;
    s_applet_env.favorites_changed = svc_favorites_changed;
    applet_bind_env(&s_applet_env);
    app_dispatch_init(&s_dispatch, s_handlers, n, caps, NULL);
    s_shell_ready = true;
    ui_service(NULL, false);
}

/* ---- observability ------------------------------------------------------ */

void gate_stats(uint32_t *transfers, uint32_t *chips, bool *linked) {
    if (transfers) *transfers = s_transfers;
    if (chips)     *chips = s_chips_sent;
    if (linked)    *linked = chipgate_connected(&s_gate);
}

const chipgate_t *gate_state(void) { return &s_gate; }

