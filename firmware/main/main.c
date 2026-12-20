/*
 * WiMon-CSUCC node firmware (ESP32-C5) - STARTER, NOT YET COMPILED OR FIELD-TESTED.
 *
 * Every WIMON_INTERVAL_S seconds the node measures, from the user's side of the Wi-Fi link:
 *   - RSSI / channel / BSSID of the connected AP and the number + strongest RSSI of neighbouring APs (active scan)
 *   - ICMP latency (mean, p95) and loss to the gateway, latency to an internet host
 *   - HTTP download throughput of a fixed file from the gateway (Wi-Fi leg) and from an external file (internet path)
 * and POSTs a JSON batch to /api/ingest. Records that cannot be delivered stay in a small RAM buffer and are re-sent next cycle.
 * (Flash persistence across reboots is a TODO - see README.)
 *
 * Throughput numbers are RELATIVE indicators of user experience, not link capacity.
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "cJSON.h"
#include "esp_event.h"
#include "esp_http_client.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_netif_sntp.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/task.h"
#include "lwip/inet.h"
#include "nvs_flash.h"
#include "ping/ping_sock.h"
#include "wimon_config.h"

static const char *TAG = "wimon";
static EventGroupHandle_t s_ev;
#define EV_CONNECTED BIT0
#define EV_PING_DONE BIT1

typedef struct {
    time_t ts; float rssi; int channel; char bssid[18]; int nbr_count; float nbr_max_rssi;
    float lat_mean, lat_p95, lat_inet, loss, thr_local, thr_inet;
} rec_t;

static rec_t s_buf[WIMON_BATCH_MAX];
static int s_n = 0, s_seq = 0;

/* ------------------------------------------------------------------ Wi-Fi */
static void on_wifi(void *arg, esp_event_base_t base, int32_t id, void *data) {
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START) esp_wifi_connect();
    else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) { xEventGroupClearBits(s_ev, EV_CONNECTED); esp_wifi_connect(); }
    else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) xEventGroupSetBits(s_ev, EV_CONNECTED);
}
static void wifi_start(void) {
    esp_netif_create_default_wifi_sta();
    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, on_wifi, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, on_wifi, NULL));
    wifi_config_t wc = {0};
    strncpy((char *)wc.sta.ssid, WIMON_WIFI_SSID, sizeof(wc.sta.ssid) - 1);
    strncpy((char *)wc.sta.password, WIMON_WIFI_PASS, sizeof(wc.sta.password) - 1);
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &wc));
    ESP_ERROR_CHECK(esp_wifi_start());
}

/* ------------------------------------------------------------------ measurements */
static void scan_neighbors(rec_t *r) {
    wifi_scan_config_t sc = {0};
    r->nbr_count = 0; r->nbr_max_rssi = -100;
    if (esp_wifi_scan_start(&sc, true) != ESP_OK) return;
    uint16_t n = 0; esp_wifi_scan_get_ap_num(&n);
    wifi_ap_record_t *aps = calloc(n ? n : 1, sizeof(*aps));
    if (!aps) return;
    esp_wifi_scan_get_ap_records(&n, aps);
    for (int i = 0; i < n; i++) {
        r->nbr_count++;
        if (aps[i].rssi > r->nbr_max_rssi) r->nbr_max_rssi = aps[i].rssi;
    }
    free(aps);
}

#define PING_N 10
static float s_rtt[PING_N]; static int s_rtt_n; static uint32_t s_tx, s_rx;
static void ping_ok(esp_ping_handle_t h, void *a) { uint32_t ms; esp_ping_get_profile(h, ESP_PING_PROF_TRIPTIME, &ms, sizeof(ms)); if (s_rtt_n < PING_N) s_rtt[s_rtt_n++] = ms; }
static void ping_end(esp_ping_handle_t h, void *a) { esp_ping_get_profile(h, ESP_PING_PROF_REQUEST, &s_tx, sizeof(s_tx)); esp_ping_get_profile(h, ESP_PING_PROF_REPLY, &s_rx, sizeof(s_rx)); xEventGroupSetBits(s_ev, EV_PING_DONE); }
static int cmpf(const void *a, const void *b) { float x = *(float *)a, y = *(float *)b; return (x > y) - (x < y); }
/* returns mean latency (ms) or -1; fills p95 and loss */
static float ping_host(const char *ip, float *p95, float *loss) {
    s_rtt_n = 0; s_tx = s_rx = 0;
    esp_ping_config_t cfg = ESP_PING_DEFAULT_CONFIG();
    ip_addr_t t; ipaddr_aton(ip, &t); cfg.target_addr = t; cfg.count = PING_N; cfg.interval_ms = 200; cfg.timeout_ms = 1000;
    esp_ping_callbacks_t cb = {.on_ping_success = ping_ok, .on_ping_end = ping_end};
    esp_ping_handle_t h; xEventGroupClearBits(s_ev, EV_PING_DONE);
    if (esp_ping_new_session(&cfg, &cb, &h) != ESP_OK) return -1;
    esp_ping_start(h);
    xEventGroupWaitBits(s_ev, EV_PING_DONE, pdTRUE, pdFALSE, pdMS_TO_TICKS(PING_N * 1300));
    esp_ping_stop(h); esp_ping_delete_session(h);
    *loss = s_tx ? 100.0f * (s_tx - s_rx) / s_tx : 100.0f;
    if (!s_rtt_n) { *p95 = -1; return -1; }
    float sum = 0; for (int i = 0; i < s_rtt_n; i++) sum += s_rtt[i];
    qsort(s_rtt, s_rtt_n, sizeof(float), cmpf);
    *p95 = s_rtt[(int)ceilf(0.95f * s_rtt_n) - 1];
    return sum / s_rtt_n;
}

/* download up to WIMON_DL_MAX_BYTES, return Mbps or -1 */
static float download_mbps(const char *url) {
    esp_http_client_config_t cfg = {.url = url, .timeout_ms = 15000, .buffer_size = 4096};
    esp_http_client_handle_t c = esp_http_client_init(&cfg);
    if (!c || esp_http_client_open(c, 0) != ESP_OK) { if (c) esp_http_client_cleanup(c); return -1; }
    esp_http_client_fetch_headers(c);
    static char buf[4096]; int64_t t0 = esp_timer_get_time(); size_t got = 0;
    while (got < WIMON_DL_MAX_BYTES) { int n = esp_http_client_read(c, buf, sizeof(buf)); if (n <= 0) break; got += n; }
    int64_t dt = esp_timer_get_time() - t0;
    esp_http_client_close(c); esp_http_client_cleanup(c);
    return (got && dt > 0) ? (float)(got * 8.0 / dt) : -1; /* bits per microsecond == Mbit/s */
}

static void measure(rec_t *r) {
    memset(r, 0, sizeof(*r)); time(&r->ts);
    wifi_ap_record_t ap;
    if (esp_wifi_sta_get_ap_info(&ap) == ESP_OK) {
        r->rssi = ap.rssi; r->channel = ap.primary;
        snprintf(r->bssid, sizeof(r->bssid), "%02X:%02X:%02X:%02X:%02X:%02X", ap.bssid[0], ap.bssid[1], ap.bssid[2], ap.bssid[3], ap.bssid[4], ap.bssid[5]);
    }
    float p95i, lossi; r->lat_mean = ping_host(WIMON_PING_GW_IP, &r->lat_p95, &r->loss);
    r->lat_inet = ping_host(WIMON_PING_INET_IP, &p95i, &lossi);
    r->thr_local = download_mbps(WIMON_GW_FILE_URL);
    r->thr_inet = download_mbps(WIMON_INET_FILE_URL);
    scan_neighbors(r);   /* last: an active scan briefly leaves the channel */
}

/* ------------------------------------------------------------------ uplink */
static cJSON *rec_json(const rec_t *r) {
    cJSON *o = cJSON_CreateObject();
    cJSON_AddNumberToObject(o, "ts", (double)r->ts);
    cJSON_AddStringToObject(o, "connected_bssid", r->bssid);
    cJSON_AddStringToObject(o, "ssid", WIMON_WIFI_SSID);
    cJSON_AddNumberToObject(o, "rssi_dbm", r->rssi);
    cJSON_AddNumberToObject(o, "channel", r->channel);
    cJSON_AddStringToObject(o, "band", r->channel > 14 ? "5 GHz" : "2.4 GHz");
    cJSON_AddNumberToObject(o, "neighbor_count", r->nbr_count);
    cJSON_AddNumberToObject(o, "neighbor_max_rssi", r->nbr_max_rssi);
    if (r->lat_mean >= 0) { cJSON_AddNumberToObject(o, "latency_ms_mean", r->lat_mean); cJSON_AddNumberToObject(o, "latency_ms_p95", r->lat_p95); }
    if (r->lat_inet >= 0) cJSON_AddNumberToObject(o, "latency_inet_ms", r->lat_inet);
    cJSON_AddNumberToObject(o, "packet_loss_pct", r->loss);
    if (r->thr_local >= 0) cJSON_AddNumberToObject(o, "throughput_local_mbps", r->thr_local);
    if (r->thr_inet >= 0) cJSON_AddNumberToObject(o, "throughput_internet_mbps", r->thr_inet);
    return o;
}
static bool post_batch(void) {
    cJSON *root = cJSON_CreateObject(), *arr = cJSON_AddArrayToObject(root, "records");
    cJSON_AddStringToObject(root, "node_id", WIMON_NODE_ID);
    cJSON_AddNumberToObject(root, "seq", ++s_seq);
    cJSON_AddStringToObject(root, "firmware", "wimon-c5/0.1.0");
    cJSON_AddNumberToObject(root, "uptime_s", (double)(esp_timer_get_time() / 1000000));
    cJSON_AddNumberToObject(root, "free_heap", esp_get_free_heap_size());
    for (int i = 0; i < s_n; i++) cJSON_AddItemToArray(arr, rec_json(&s_buf[i]));
    char *body = cJSON_PrintUnformatted(root); cJSON_Delete(root);
    esp_http_client_config_t cfg = {.url = WIMON_SERVER_URL "/api/ingest", .method = HTTP_METHOD_POST, .timeout_ms = 10000};
    esp_http_client_handle_t c = esp_http_client_init(&cfg);
    esp_http_client_set_header(c, "Content-Type", "application/json");
    if (strlen(WIMON_API_KEY)) esp_http_client_set_header(c, "X-API-Key", WIMON_API_KEY);
    esp_http_client_set_post_field(c, body, strlen(body));
    bool ok = esp_http_client_perform(c) == ESP_OK && esp_http_client_get_status_code(c) == 200;
    esp_http_client_cleanup(c); free(body);
    ESP_LOGI(TAG, "uplink %s (%d records)", ok ? "ok" : "FAILED", s_n);
    return ok;
}

/* ------------------------------------------------------------------ main */
static void node_task(void *arg) {
    xEventGroupWaitBits(s_ev, EV_CONNECTED, pdFALSE, pdFALSE, portMAX_DELAY);
    esp_sntp_config_t sn = ESP_NETIF_SNTP_DEFAULT_CONFIG("pool.ntp.org");   /* timestamps must be real UTC */
    esp_netif_sntp_init(&sn);
    if (esp_netif_sntp_sync_wait(pdMS_TO_TICKS(15000)) != ESP_OK) ESP_LOGW(TAG, "NTP not synced yet - server will stamp records on arrival");
    for (;;) {
        xEventGroupWaitBits(s_ev, EV_CONNECTED, pdFALSE, pdFALSE, portMAX_DELAY);
        rec_t r; measure(&r);
        if (s_n == WIMON_BATCH_MAX) { memmove(&s_buf[0], &s_buf[1], sizeof(rec_t) * (WIMON_BATCH_MAX - 1)); s_n--; }   /* drop oldest */
        s_buf[s_n++] = r;
        ESP_LOGI(TAG, "rssi %.0f dBm  lat %.1f ms  loss %.1f%%  wifi %.1f Mbps  inet %.1f Mbps  nbrs %d", r.rssi, r.lat_mean, r.loss, r.thr_local, r.thr_inet, r.nbr_count);
        if (post_batch()) s_n = 0;
        vTaskDelay(pdMS_TO_TICKS(WIMON_INTERVAL_S * 1000));
    }
}
void app_main(void) {
    ESP_ERROR_CHECK(nvs_flash_init());
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    s_ev = xEventGroupCreate();
    wifi_start();
    xTaskCreate(node_task, "wimon", 8192, NULL, 5, NULL);
}
