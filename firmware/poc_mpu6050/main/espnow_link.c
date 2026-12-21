// ตัวส่ง ESP-NOW → ESP32 bridge
//
// ทำไม ESP-NOW ไม่ใช่ Bluetooth: ไม่ต้องจับคู่ ใช้วิทยุ WiFi ตัวเดิม (เปิด BT คู่กับ WiFi กิน RAM + แย่งเวลาออกอากาศ)
//
// 🚨 กับดัก
//   - ช่องต้องตรงกับ bridge · peer.channel = 0 = ใช้ช่องที่ STA ต่ออยู่ → ทั้งสองบอร์ดต้องต่อ hotspot เดียวกัน
//   - unicast ได้ ACK ระดับ MAC (รู้ว่าถึง) · broadcast ไม่มี ACK (send cb บอกสำเร็จเสมอ แม้ไม่มีใครฟัง)
//     → BRIDGE_MAC ยังเป็น FF..FF = โหมดค้นหา ใช้ตอนยังไม่รู้ MAC ของ bridge เท่านั้น
//   - payload v1 ≤ 250 ไบต์ (ESP_NOW_MAX_DATA_LEN) · ยาวกว่านั้น bridge ที่เป็น v1 รับไม่ได้
//   - send cb วิ่งใน task ของ WiFi → ทำแค่นับ ห้ามทำงานหนัก/บล็อก
#include "espnow_link.h"
#include <string.h>
#include "esp_now.h"
#include "esp_wifi.h"
#include "esp_mac.h"
#include "esp_log.h"
#include "config.h"

static const char *TAG = "espnow";
static const uint8_t s_peer[ESP_NOW_ETH_ALEN] = BRIDGE_MAC;
static volatile uint32_t s_sent, s_ok, s_fail;
static bool s_broadcast;

static void send_cb(const esp_now_send_info_t *tx, esp_now_send_status_t st)
{
    if (st == ESP_NOW_SEND_SUCCESS) s_ok++; else s_fail++;
}

void espnow_link_start(void)
{
    // power save ของ STA ทำให้วิทยุหลับระหว่าง beacon → ACK / แพ็กเก็ตหลุดเป็นช่วงๆ
    ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE));
    ESP_ERROR_CHECK(esp_now_init());
    ESP_ERROR_CHECK(esp_now_register_send_cb(send_cb));

    static const uint8_t bcast[ESP_NOW_ETH_ALEN] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
    s_broadcast = memcmp(s_peer, bcast, ESP_NOW_ETH_ALEN) == 0;

    esp_now_peer_info_t p = {0};
    memcpy(p.peer_addr, s_peer, ESP_NOW_ETH_ALEN);
    p.channel = 0;              // ช่องปัจจุบันของ STA
    p.ifidx = WIFI_IF_STA;
    p.encrypt = false;          // ⬜ PoC ไม่เข้ารหัส · ของจริงตั้ง PMK/LMK
    ESP_ERROR_CHECK(esp_now_add_peer(&p));

    uint8_t me[6];
    uint8_t ch = 0;
    wifi_second_chan_t ch2;
    esp_wifi_get_mac(WIFI_IF_STA, me);
    esp_wifi_get_channel(&ch, &ch2);
    ESP_LOGI(TAG, "this board MAC " MACSTR "  (put into GREEN_MAC of uart_mqtt_bridge/main/config.h)", MAC2STR(me));
    if (s_broadcast) {
        ESP_LOGW(TAG, "BRIDGE_MAC is FF:FF:FF:FF:FF:FF -> broadcast, no ACK (ok counter means nothing)");
    } else {
        ESP_LOGI(TAG, "peer bridge " MACSTR " on channel %u", MAC2STR(s_peer), ch);
    }
}

bool espnow_link_send(const char *data, size_t len)
{
    if (len > ESP_NOW_MAX_DATA_LEN) {
        ESP_LOGE(TAG, "payload %u bytes > %d, not sent", (unsigned)len, ESP_NOW_MAX_DATA_LEN);
        return false;
    }
    esp_err_t r = esp_now_send(s_peer, (const uint8_t *)data, len);
    if (r != ESP_OK) {
        ESP_LOGW(TAG, "esp_now_send: %s", esp_err_to_name(r));
        return false;
    }
    s_sent++;
    return true;
}

uint32_t espnow_link_sent(void) { return s_sent; }
uint32_t espnow_link_ok(void) { return s_ok; }
uint32_t espnow_link_fail(void) { return s_fail; }
