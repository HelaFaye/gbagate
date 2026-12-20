/*
 * mmo_ws_esp32s3.c -- the board's MMO v1 byte stream over a raw WebSocket.
 *
 * Unlike Celio, this is not Socket.IO. Each WebSocket binary payload carries
 * the existing SLIP-framed src/mmo_net.c bytes. The endpoint is set by the
 * user in wifi.txt or the setup page; no server hostname is built in.
 *
 * The link/relay task never waits on TCP/TLS. It publishes only the newest
 * MN_STATE under a short critical section; this worker owns the socket, sends
 * MN_HELLO after each reconnect, and folds disconnected state changes into
 * the latest snapshot. Server messages are decoded here and returned to the
 * relay through mmo_from_server().
 */

#include <string.h>

#include "esp_crt_bundle.h"
#include "esp_err.h"
#include "esp_log.h"
#include "esp_transport.h"
#include "esp_transport_ssl.h"
#include "esp_transport_tcp.h"
#include "esp_transport_ws.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "mmo_net.h"
#include "net_esp32s3.h"
#include "wifi_cfg.h"

static const char *TAG = "mmo_ws";
#define CONNECT_TIMEOUT_MS 8000
#define SEND_TIMEOUT_MS    2000
#define RECONNECT_DELAY_MS 500
#define TASK_STACK         8192
#define RX_CHUNK           256

static portMUX_TYPE s_guard = portMUX_INITIALIZER_UNLOCKED;
static TaskHandle_t s_task;
static bool s_wanted;
static bool s_busy;
static bool s_have_state;
static uint32_t s_generation;
static mn_msg_t s_latest_state;
static uint32_t s_received;
static uint32_t s_bad;

extern void mmo_from_server(const mn_msg_t *m);

static bool wanted(void) {
    portENTER_CRITICAL(&s_guard);
    const bool value = s_wanted;
    portEXIT_CRITICAL(&s_guard);
    return value;
}

static void busy_set(bool value) {
    portENTER_CRITICAL(&s_guard);
    s_busy = value;
    portEXIT_CRITICAL(&s_guard);
}

static void state_snapshot(mn_msg_t *out, uint32_t *generation, bool *have) {
    portENTER_CRITICAL(&s_guard);
    *out = s_latest_state;
    *generation = s_generation;
    *have = s_have_state;
    portEXIT_CRITICAL(&s_guard);
}

static bool send_message(esp_transport_handle_t ws, const mn_msg_t *m) {
    uint8_t frame[MN_MAX_FRAMED];
    const size_t len = mn_encode(m, frame, sizeof frame);
    if (!len) return false;
    const int sent = esp_transport_ws_send_raw(
        ws,
        (ws_transport_opcodes_t)(WS_TRANSPORT_OPCODES_BINARY | WS_TRANSPORT_OPCODES_FIN),
        (const char *)frame, (int)len, SEND_TIMEOUT_MS);
    return sent == (int)len;
}

static void receive_bytes(mn_rx_t *rx, const uint8_t *bytes, size_t len) {
    const uint32_t bad_before = rx->bad;
    for (size_t i = 0; i < len; i++) {
        mn_msg_t message;
        if (mn_rx_byte(rx, bytes[i], &message)) {
            portENTER_CRITICAL(&s_guard);
            s_received++;
            portEXIT_CRITICAL(&s_guard);
            mmo_from_server(&message);
        }
    }
    if (rx->bad != bad_before) {
        portENTER_CRITICAL(&s_guard);
        s_bad += rx->bad - bad_before;
        portEXIT_CRITICAL(&s_guard);
    }
}

static void ws_session(const char *url) {
    bool tls = false;
    char host[WIFI_URL_MAX + 1], path[WIFI_URL_MAX + 1];
    uint16_t port = 0;
    if (!wifi_ws_url_split(url, &tls, host, sizeof host, &port, path, sizeof path)) {
        ESP_LOGE(TAG, "configured MMO URL is not a usable WebSocket endpoint");
        return;
    }

    esp_transport_list_handle_t list = esp_transport_list_init();
    if (!list) {
        ESP_LOGE(TAG, "could not allocate transport list");
        return;
    }
    esp_transport_handle_t base = tls ? esp_transport_ssl_init() : esp_transport_tcp_init();
    if (!base) {
        ESP_LOGE(TAG, "could not allocate %s transport", tls ? "TLS" : "TCP");
        esp_transport_list_destroy(list);
        return;
    }
    if (tls) {
        esp_transport_ssl_crt_bundle_attach(base, esp_crt_bundle_attach);
    }
    esp_transport_list_add(list, base, tls ? "ssl" : "tcp");
    esp_transport_handle_t ws = esp_transport_ws_init(base);
    if (!ws) {
        ESP_LOGE(TAG, "could not allocate WebSocket transport");
        esp_transport_list_destroy(list);
        return;
    }
    esp_transport_list_add(list, ws, tls ? "wss" : "ws");
    esp_transport_ws_set_path(ws, path);

    if (esp_transport_connect(ws, host, port, CONNECT_TIMEOUT_MS) < 0) {
        ESP_LOGW(TAG, "MMO endpoint %s:%u did not answer", host, (unsigned)port);
        esp_transport_list_destroy(list);
        return;
    }

    ESP_LOGI(TAG, "MMO raw WebSocket connected to %s:%u%s", host, (unsigned)port, path);
    mn_rx_t rx;
    mn_rx_init(&rx);

    mn_msg_t hello = { .type = MN_HELLO, .version = MMO_NET_VERSION };
    if (!send_message(ws, &hello)) {
        ESP_LOGW(TAG, "MMO HELLO send failed");
        esp_transport_close(ws);
        esp_transport_list_destroy(list);
        return;
    }

    uint32_t sent_generation = 0;
    mn_msg_t latest;
    uint32_t generation = 0;
    bool have_state = false;
    state_snapshot(&latest, &generation, &have_state);
    if (have_state) {
        if (!send_message(ws, &latest)) {
            ESP_LOGW(TAG, "initial MMO state send failed");
            esp_transport_close(ws);
            esp_transport_list_destroy(list);
            return;
        }
        sent_generation = generation;
    }

    uint8_t chunk[RX_CHUNK];
    while (wanted()) {
        /* The link task only updates the snapshot; this task alone touches ws. */
        state_snapshot(&latest, &generation, &have_state);
        if (have_state && generation != sent_generation) {
            if (!send_message(ws, &latest)) {
                ESP_LOGW(TAG, "MMO state send failed; reconnecting");
                break;
            }
            sent_generation = generation;
        }

        const int ready = esp_transport_poll_read(ws, 50);
        if (ready < 0) break;
        if (ready == 0) continue;

        const int n = esp_transport_read(ws, (char *)chunk, sizeof chunk, 1000);
        const int opcode = esp_transport_ws_get_read_opcode(ws);
        if (n < 0 || opcode == WS_TRANSPORT_OPCODES_CLOSE) break;
        if (n == 0) continue; /* pong/control frame answered by transport */
        if (opcode == WS_TRANSPORT_OPCODES_BINARY ||
            opcode == WS_TRANSPORT_OPCODES_CONT) {
            receive_bytes(&rx, chunk, (size_t)n);
        }
        /* Text frames are not the MMO v1 wire protocol; ignore them. */
    }

    esp_transport_close(ws);
    esp_transport_list_destroy(list);
    ESP_LOGI(TAG, "MMO WebSocket disconnected (received=%lu bad=%lu)",
             (unsigned long)s_received, (unsigned long)s_bad);
}

static void mmo_ws_task(void *arg) {
    (void)arg;
    for (;;) {
        portENTER_CRITICAL(&s_guard);
        const bool run = s_wanted;
        if (run) s_busy = true;
        portEXIT_CRITICAL(&s_guard);

        if (!run) {
            ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
            continue;
        }

        net_view_t view;
        char url[WIFI_URL_MAX + 1];
        net_view(&view);
        if (view.state == NET_UP && net_mmo_url(url, sizeof url)) {
            ws_session(url);
        }

        busy_set(false);
        if (wanted()) {
            /* A short, interruptible backoff prevents a hot reconnect loop. */
            ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(RECONNECT_DELAY_MS));
        }
    }
}

esp_err_t mmo_ws_init(void) {
    if (!net_mmo_configured()) return ESP_ERR_INVALID_STATE;
    if (s_task) return ESP_OK;
    if (xTaskCreatePinnedToCore(mmo_ws_task, "mmo_ws", TASK_STACK, NULL, 3,
                                &s_task, 0) != pdPASS) {
        s_task = NULL;
        ESP_LOGE(TAG, "could not create MMO WebSocket task");
        return ESP_ERR_NO_MEM;
    }
    return ESP_OK;
}

/* Called only after mmo_relay_init() has armed the relay. */
esp_err_t mmo_ws_start(void) {
    if (!s_task || !net_mmo_configured()) return ESP_ERR_INVALID_STATE;
    portENTER_CRITICAL(&s_guard);
    s_wanted = true;
    portEXIT_CRITICAL(&s_guard);
    xTaskNotifyGive(s_task);
    return ESP_OK;
}

/* net_suspend also calls this. A timeout leaves Wi-Fi as the sole radio owner. */
bool mmo_ws_stop_wait(void) {
    if (!s_task) return true;
    portENTER_CRITICAL(&s_guard);
    s_wanted = false;
    portEXIT_CRITICAL(&s_guard);
    xTaskNotifyGive(s_task);

    for (unsigned waited = 0; waited < 12000; waited += 10) {
        portENTER_CRITICAL(&s_guard);
        const bool active = s_busy;
        portEXIT_CRITICAL(&s_guard);
        if (!active) return true;
        vTaskDelay(pdMS_TO_TICKS(10));
    }
    ESP_LOGE(TAG, "MMO WebSocket did not stop before the radio hand-off deadline");
    return false;
}

void mmo_net_send(const mn_msg_t *m) {
    if (!m || m->type != MN_STATE) return;
    portENTER_CRITICAL(&s_guard);
    s_latest_state = *m;
    s_have_state = true;
    s_generation++;
    portEXIT_CRITICAL(&s_guard);
}

void mmo_net_counts(uint32_t *msgs, uint32_t *bad) {
    portENTER_CRITICAL(&s_guard);
    if (msgs) *msgs = s_received;
    if (bad) *bad = s_bad;
    portEXIT_CRITICAL(&s_guard);
}
