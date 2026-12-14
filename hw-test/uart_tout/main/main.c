/* uart_tout -- does the ESP32-S3 raise its UART receive timeout
 * (RXFIFO_TOUT) again after INT_CLR clears it while bytes still wait in the
 * RX FIFO?
 *
 * qemu_esp32's patch 0042 makes QEMU's model do so. The TRM says only that
 * the timeout comes when receiving a byte takes longer than RX_TOUT_THRHD
 * bit times; what the chip does after a clear with bytes left is not written
 * down. gbagate's tunnel lost a server message in QEMU without 0042: the
 * timeout fired, ESP-IDF's handler drained the FIFO, more bytes came and
 * their timeout fired before the handler's INT_CLR, which cleared it. If the
 * chip does not raise it again, the same can happen on a board, and the fix
 * belongs in the firmware's reading of the UART, not in QEMU.
 *
 * UART1, no driver and no interrupt: the registers only (ESP-IDF's LL), at
 * 115200 baud, a timeout of 10 bit times (87 us), RX full at 120. Bytes come
 * back through the UART's own loopback (CONF0.LOOPBACK): nothing to wire.
 * QEMU does not model the loopback, so there bytes written go out on its
 * serial port and come back if something echoes them (tools/qemu_check.py).
 *
 * Each case prints a line; the last line says what the chip did:
 *   uart_tout: RESULT rearm=<0|1> ...
 */
#include <stdio.h>
#include <string.h>

#include "driver/uart.h"
#include "esp_rom_sys.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "hal/uart_ll.h"

#define PORT     UART_NUM_1
#define TOUT     UART_INTR_RXFIFO_TOUT
#define IDLE_US  5000                     /* 57 timeouts' worth of idle line */

static uart_dev_t *hw;

static int tout(void) { return (uart_ll_get_intraw_mask(hw) & TOUT) != 0; }
static int rx_len(void) { return (int)uart_ll_get_rxfifo_len(hw); }
static void clear(void) { uart_ll_clr_intsts_mask(hw, TOUT); }

static void drain(void) {
    uint8_t b[128];
    int n;
    while ((n = rx_len()) > 0) uart_ll_read_rxfifo(hw, b, n > 128 ? 128 : n);
}

static int take(int n) {
    uint8_t b[128];
    if (n > rx_len()) n = rx_len();
    uart_ll_read_rxfifo(hw, b, n);
    return n;
}

/* n bytes out; back in through the loopback (or an echo): until rx_len has
 * grown by n, at most 2 s */
static int send(int n) {
    static const uint8_t data[] = "0123456789abcdef";
    const int want = rx_len() + n;
    uart_ll_write_txfifo(hw, data, n);
    const int64_t end = esp_timer_get_time() + 2000000;
    while (rx_len() < want && esp_timer_get_time() < end) esp_rom_delay_us(50);
    return rx_len() >= want;
}

static void start(void) {
    drain();
    esp_rom_delay_us(IDLE_US);
    clear();
}

int main_cases(void) {
    int ok = 1;

    /* 1: the timeout comes on an idle line with bytes waiting (sanity) */
    start();
    ok &= send(3);
    esp_rom_delay_us(IDLE_US);
    const int c1 = tout();
    printf("uart_tout: case 1, 3 bytes, line idle: TOUT %d (want 1), FIFO %d\n", c1, rx_len());

    /* 2: cleared with all 3 still waiting, nothing read: does it come again? */
    clear();
    const int c2_now = tout();
    esp_rom_delay_us(IDLE_US);
    const int c2 = tout();
    printf("uart_tout: case 2, cleared with %d bytes left, none read: TOUT at once %d, after the idle time %d\n",
           rx_len(), c2_now, c2);

    /* 3: one read, two left, cleared: does it come again? */
    take(1);
    clear();
    esp_rom_delay_us(IDLE_US);
    const int c3 = tout();
    printf("uart_tout: case 3, one read, cleared with %d left: TOUT after the idle time %d\n", rx_len(), c3);

    /* 4: gbagate's case. The timeout comes; the FIFO is read empty (as
     * ESP-IDF's handler does); two more bytes come and their timeout fires
     * before the clear; cleared with them waiting. */
    start();
    ok &= send(3);
    esp_rom_delay_us(IDLE_US);
    const int c4_first = tout();
    drain();
    ok &= send(2);
    esp_rom_delay_us(IDLE_US);
    const int c4_second = tout();
    clear();
    esp_rom_delay_us(IDLE_US);
    const int c4 = tout();
    printf("uart_tout: case 4, TOUT %d, read empty, 2 more came (TOUT %d), cleared with %d left: TOUT after the idle time %d\n",
           c4_first, c4_second, rx_len(), c4);

    /* 5: the control. Read empty, cleared: it must stay away */
    drain();
    clear();
    esp_rom_delay_us(IDLE_US);
    const int c5 = tout();
    printf("uart_tout: case 5, cleared with the FIFO empty: TOUT after the idle time %d (want 0)\n", c5);

    const int sane = ok && c1 == 1 && c4_first == 1 && c4_second == 1 && c5 == 0 && c2_now == 0;
    printf("uart_tout: RESULT rearm=%d none_read=%d one_read=%d after_drain=%d sane=%d\n",
           c4, c2, c3, c4, sane);
    return sane;
}

void app_main(void) {
    const uart_config_t cfg = {
        .baud_rate = 115200,
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    ESP_ERROR_CHECK(uart_param_config(PORT, &cfg));   /* clock and format; no driver, no ISR */
    hw = UART_LL_GET_HW(PORT);
    uart_ll_disable_intr_mask(hw, UART_LL_INTR_MASK);
    uart_ll_set_rxfifo_full_thr(hw, 120);
    uart_ll_set_rx_tout(hw, 10);
    uart_ll_set_loop_back(hw, true);
    vTaskDelay(pdMS_TO_TICKS(500));                   /* the USB console comes up */
    printf("uart_tout: UART1, 115200, RX timeout 10 bit times, loopback on\n");
    for (int run = 1;; run++) {
        printf("uart_tout: run %d\n", run);
        main_cases();
        vTaskDelay(pdMS_TO_TICKS(3000));
    }
}
