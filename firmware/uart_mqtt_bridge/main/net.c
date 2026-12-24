// WiFi → SNTP → MQTT เข้า ThingsBoard
// บทเรียนจาก simulate.py: นับที่ส่งเทียบกับที่ broker ตอบรับ (PUBACK) ไม่ใช่เชื่อว่าส่งแล้วคือถึง
// ต้นฉบับ: firmware/poc_mpu6050/main/net.c (ใช้งานได้จริง 2026-12-16) · ที่นี่เพิ่ม net_ready() · net_rssi()
// และเรียกก่อน net_start() ได้โดยไม่พัง · แก้บั๊กที่ไหนให้ตามแก้อีกไฟล์ด้วย
#include "net.h"
#include <string.h>
#include <time.h>
#include <sys/time.h>
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "esp_wifi.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "esp_netif_sntp.h"
#include "esp_log.h"
#include "mqtt_client.h"

#if __has_include("secrets.h")
#include "secrets.h"
#else
#error "ไม่มี main/secrets.h — คัด main/secrets.h.example เป็น secrets.h แล้วใส่ WiFi + access token"
#endif

#define TB_TOPIC  "v1/devices/me/telemetry"
#define WIFI_OK   BIT0
#define MQTT_OK   BIT1

static const char *TAG = "net";
static EventGroupHandle_t s_ev;
static esp_mqtt_client_handle_t s_mqtt;
static volatile uint32_t s_sent, s_acked;

// รับเหตุการณ์ WiFi/IP จากระบบ แล้วตั้ง/ล้างธง WIFI_OK
static void wifi_handler(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    // WiFi เริ่มทำงาน → เริ่มต่อ AP
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START) {
        esp_wifi_connect();
    // หลุดจาก AP (หรือต่อไม่ติด) → ล้างธง แล้วลองต่อใหม่ทันที (วนไปเรื่อยๆ)
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        xEventGroupClearBits(s_ev, WIFI_OK);
        wifi_event_sta_disconnected_t *d = data;
        // reason 15 / 204 ส่วนใหญ่ = รหัสผ่านผิด · 201 = หา SSID ไม่เจอ (ESP32 ใช้ได้แค่ 2.4 GHz)
        ESP_LOGW(TAG, "WiFi disconnected, reason %d — retrying", d->reason);
        esp_wifi_connect();
    // ได้ IP แล้ว = ใช้เน็ตได้จริง → ตั้งธง WIFI_OK
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        ip_event_got_ip_t *e = data;
        ESP_LOGI(TAG, "WiFi OK, IP " IPSTR, IP2STR(&e->ip_info.ip));
        xEventGroupSetBits(s_ev, WIFI_OK);
    }
}

// รับเหตุการณ์ MQTT: ต่อได้/หลุด (ธง MQTT_OK) · broker ตอบรับ publish (นับ s_acked) · error (พิมพ์สาเหตุที่น่าจะเป็น)
static void mqtt_handler(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    esp_mqtt_event_handle_t e = data;
    switch ((esp_mqtt_event_id_t)id) {
    case MQTT_EVENT_CONNECTED:
        ESP_LOGI(TAG, "MQTT connected to ThingsBoard");
        xEventGroupSetBits(s_ev, MQTT_OK);
        break;
    case MQTT_EVENT_DISCONNECTED:
        ESP_LOGW(TAG, "MQTT disconnected");
        xEventGroupClearBits(s_ev, MQTT_OK);
        break;
    case MQTT_EVENT_PUBLISHED:          // ได้ PUBACK ของข้อความ QoS 1 = ถึง broker จริง
        s_acked++;
        break;
    case MQTT_EVENT_ERROR:
        // broker ปฏิเสธการต่อ (token/host ผิด) แยกจาก error ทางเครือข่าย (ต่อไม่ถึงเลย)
        if (e->error_handle->error_type == MQTT_ERROR_TYPE_CONNECTION_REFUSED) {
            ESP_LOGE(TAG, "broker refused, code %d (5 = not authorized: check TB_TOKEN and that TB_URI is the .eu. host)",
                     (int)e->error_handle->connect_return_code);
        } else {
            ESP_LOGE(TAG, "MQTT error type %d (network blocked? company network blocks 1883 — use own hotspot)",
                     (int)e->error_handle->error_type);
        }
        break;
    default:
        break;
    }
}

// เริ่มเน็ตทั้งชุด: WiFi (รอสูงสุด 30 s) → NTP (รอสูงสุด 10 s) → MQTT
// ไม่ว่าแต่ละขั้นจะสำเร็จหรือไม่ ฟังก์ชันนี้กลับเสมอ ส่วนที่ยังไม่ติดจะลองต่อเองเบื้องหลัง
void net_start(void)
{
    s_ev = xEventGroupCreate();
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));
    ESP_ERROR_CHECK(esp_event_handler_instance_register(WIFI_EVENT, ESP_EVENT_ANY_ID, wifi_handler, NULL, NULL));
    ESP_ERROR_CHECK(esp_event_handler_instance_register(IP_EVENT, IP_EVENT_STA_GOT_IP, wifi_handler, NULL, NULL));

    wifi_config_t wc = {0};
    strlcpy((char *)wc.sta.ssid, WIFI_SSID, sizeof wc.sta.ssid);
    strlcpy((char *)wc.sta.password, WIFI_PASS, sizeof wc.sta.password);
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &wc));
    ESP_ERROR_CHECK(esp_wifi_start());

    // รอให้ได้ IP ไม่เกิน 30 s · ไม่ได้ก็ไปต่อ (wifi_handler ลองต่อใหม่ให้เรื่อยๆ)
    if (!(xEventGroupWaitBits(s_ev, WIFI_OK, pdFALSE, pdTRUE, pdMS_TO_TICKS(30000)) & WIFI_OK)) {
        ESP_LOGW(TAG, "no WiFi after 30 s — keep retrying in background");
    }

    // เวลาจริงไว้ใส่ ts · ไม่ได้ก็ยังส่งได้ (ThingsBoard ประทับเวลาตอนรับแทน)
    esp_sntp_config_t sc = ESP_NETIF_SNTP_DEFAULT_CONFIG("pool.ntp.org");
    esp_netif_sntp_init(&sc);
    if (esp_netif_sntp_sync_wait(pdMS_TO_TICKS(10000)) != ESP_OK) {
        ESP_LOGW(TAG, "NTP not synced yet — sending without ts");
    }

    esp_mqtt_client_config_t mc = {
        .broker.address.uri = TB_URI,
        .credentials.username = TB_TOKEN,       // ThingsBoard: username = access token
    };
    s_mqtt = esp_mqtt_client_init(&mc);
    esp_mqtt_client_register_event(s_mqtt, ESP_EVENT_ANY_ID, mqtt_handler, NULL);
    esp_mqtt_client_start(s_mqtt);
}

// พร้อมส่งไหม = ต่อ MQTT อยู่ · เรียกก่อน net_start() ได้ (s_ev ยังเป็น NULL → false)
bool net_ready(void)
{
    return s_ev && (xEventGroupGetBits(s_ev) & MQTT_OK);
}

// ความแรงสัญญาณ WiFi (dBm) · ไม่ได้ต่ออยู่ → 0
int net_rssi(void)
{
    wifi_ap_record_t ap;
    if (!s_ev || !(xEventGroupGetBits(s_ev) & WIFI_OK)) return 0;
    return esp_wifi_sta_get_ap_info(&ap) == ESP_OK ? ap.rssi : 0;
}

// publish หนึ่งข้อความแบบ QoS 1 · true = เข้าคิวของไลบรารี MQTT แล้ว (ยังไม่ใช่ broker ตอบรับ ดู s_acked)
bool net_publish(const char *topic, const char *json)
{
    if (!net_ready()) return false;     // ไม่ได้ต่อ MQTT → ไม่ส่ง ให้ผู้เรียกตอบ ERR offline
    int id = esp_mqtt_client_publish(s_mqtt, topic, json, 0, 1, 0);   // QoS 1
    if (id < 0) return false;           // คิวของไลบรารีเต็ม / ส่งไม่ได้
    s_sent++;
    return true;
}

// publish เข้า device ตัวเอง (topic telemetry มาตรฐานของ ThingsBoard)
bool net_publish_telemetry(const char *json)
{
    return net_publish(TB_TOPIC, json);
}

// เวลาจริงเป็น ms (UTC) · ยังไม่ sync NTP → 0 (ผู้เรียกจะไม่ใส่ ts)
int64_t net_time_ms(void)
{
    struct timeval tv;
    gettimeofday(&tv, NULL);
    if (tv.tv_sec < 1700000000) return 0;     // ก่อนปี 2023 = ยังไม่ sync
    return (int64_t)tv.tv_sec * 1000 + tv.tv_usec / 1000;
}

// ตัวนับให้ publish_status(): publish ที่เข้าคิว · ที่ broker ตอบรับ
uint32_t net_sent(void) { return s_sent; }
uint32_t net_acked(void) { return s_acked; }
