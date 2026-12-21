// ตัวรับ ESP-NOW ← บอร์ดเขียว
//
// 🚨 กับดัก
//   - recv cb วิ่งใน task ของ WiFi → ห้ามเขียน UART / พิมพ์ log ยาว / บล็อก ในนั้น
//     ทำแค่คัดลอกลงคิว แล้วให้ task ของเราทำต่อ (คิวเต็ม = นับ drop ไม่รอ)
//   - power save ของ STA ทำให้วิทยุหลับระหว่าง beacon → แพ็กเก็ต ESP-NOW หลุดเป็นช่วงๆ → ปิด (WIFI_PS_NONE)
//   - ฟังบนช่องที่ STA ต่ออยู่เท่านั้น · ระหว่าง WiFi หลุดแล้วสแกนหา AP วิทยุกระโดดช่อง → แพ็กเก็ตหายช่วงนั้น
//   - ESP-NOW ไม่มีการกรองผู้ส่ง → อุปกรณ์อื่นแถวนั้นส่งเข้ามาได้ · กรองด้วย GREEN_MAC
//   - unicast ที่ ACK หาย ผู้ส่งส่งซ้ำได้ → ข้อความเดียวกันอาจมาสองครั้ง · ตรวจด้วย "seq" ปลายทาง (M1W)
#include "espnow_rx.h"
#include <string.h>
#include <inttypes.h>
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "esp_now.h"
#include "esp_wifi.h"
#include "esp_mac.h"
#include "esp_log.h"
#include "config.h"
#include "line_check.h"

typedef struct {
    uint8_t mac[ESP_NOW_ETH_ALEN];
    int8_t rssi;
    uint8_t len;
    char data[ESP_NOW_MAX_DATA_LEN + 1];
} en_msg_t;

static const char *TAG = "espnow";
static const uint8_t s_green[ESP_NOW_ETH_ALEN] = GREEN_MAC;
static bool s_accept_any;
static QueueHandle_t s_q;
static espnow_sink_t s_sink;
static volatile uint32_t s_rx, s_bad, s_drop, s_other;

static void recv_cb(const esp_now_recv_info_t *info, const uint8_t *data, int len)
{
    if (!s_accept_any && memcmp(info->src_addr, s_green, ESP_NOW_ETH_ALEN) != 0) {
        s_other++;
        return;
    }
    en_msg_t m;
    memcpy(m.mac, info->src_addr, ESP_NOW_ETH_ALEN);
    m.rssi = info->rx_ctrl ? info->rx_ctrl->rssi : 0;
    if (len < 0) len = 0;
    if (len > ESP_NOW_MAX_DATA_LEN) len = ESP_NOW_MAX_DATA_LEN;
    m.len = (uint8_t)len;
    memcpy(m.data, data, len);
    if (xQueueSend(s_q, &m, 0) != pdTRUE) s_drop++;
}

static void rx_task(void *arg)
{
    static en_msg_t m;
    uint32_t other_logged = 0;
    while (1) {
        if (xQueueReceive(s_q, &m, pdMS_TO_TICKS(10000)) != pdTRUE) {
            if (s_other != other_logged) {
                ESP_LOGW(TAG, "%" PRIu32 " packets from other MACs ignored so far", s_other);
                other_logged = s_other;
            }
            continue;
        }
        m.data[m.len] = '\0';
        bool has_ts;
        line_result_t r = line_check(m.data, m.len, &has_ts);
        if (r != LINE_OK) {
            s_bad++;
            ESP_LOGW(TAG, "from " MACSTR " rejected (%s, %u bytes): %.60s",
                     MAC2STR(m.mac), line_result_str(r), m.len, m.data);
            continue;
        }
        s_rx++;
        ESP_LOGI(TAG, "rx #%" PRIu32 " from " MACSTR " rssi %d, %u bytes: %s",
                 s_rx, MAC2STR(m.mac), m.rssi, m.len, m.data);
        if (s_sink) s_sink(m.data, m.len);
    }
}

void espnow_rx_start(espnow_sink_t sink)
{
    static const uint8_t zero[ESP_NOW_ETH_ALEN] = {0};
    s_accept_any = memcmp(s_green, zero, ESP_NOW_ETH_ALEN) == 0;
    s_sink = sink;
    s_q = xQueueCreate(8, sizeof(en_msg_t));
    xTaskCreate(rx_task, "espnow_rx", 4096, NULL, 4, NULL);

    ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE));
    ESP_ERROR_CHECK(esp_now_init());
    ESP_ERROR_CHECK(esp_now_register_recv_cb(recv_cb));

    uint8_t me[6];
    uint8_t ch = 0;
    wifi_second_chan_t ch2;
    esp_wifi_get_mac(WIFI_IF_STA, me);
    esp_wifi_get_channel(&ch, &ch2);
    ESP_LOGI(TAG, "listening on channel %u · this board MAC " MACSTR
             "  (put into BRIDGE_MAC of poc_mpu6050/main/config.h)", ch, MAC2STR(me));
    if (s_accept_any) {
        ESP_LOGW(TAG, "GREEN_MAC is 00:00:00:00:00:00 -> accepting any sender (discovery mode)");
    } else {
        ESP_LOGI(TAG, "accepting only " MACSTR, MAC2STR(s_green));
    }
}

uint32_t espnow_rx_count(void) { return s_rx; }
uint32_t espnow_rx_bad(void) { return s_bad; }
uint32_t espnow_rx_drop(void) { return s_drop; }
uint32_t espnow_rx_other(void) { return s_other; }
