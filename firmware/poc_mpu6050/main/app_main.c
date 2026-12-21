// PoC ขั้น 1 — บอร์ดเขียว ESP32 + MPU6050 → ThingsBoard
//
// ทำอะไร
//   1. ถ้ายังไม่รู้ขา I2C (config.h = -1) → สแกนหา แล้วหยุดรอให้ใส่ขา
//   2. อ่าน accel ผ่าน FIFO ที่ ~1 kHz · ตัดเป็นหน้าต่าง WINDOW_N ตัวอย่าง
//   3. คำนวณ rms ต่อแกน (ลบค่าเฉลี่ยก่อน = ตัดแรงโน้มถ่วง 1 g ออก เหลือแต่การสั่น)
//   4. ทุก PUBLISH_PERIOD_S ส่ง 8 ค่าขึ้น ThingsBoard
//      SEND_VIA_ESPNOW=1 (config.h) → ส่ง payload เดียวกันทาง ESP-NOW ไปหา ESP32 bridge แทน (W1)
//
// ค่าสถานะที่ส่งไปด้วย — บทเรียน "ข้อความไหลครบ ≠ ระบบใช้งานได้" (CLAUDE.md หัวข้อ 7)
//   fs_hz     อัตราสุ่มที่วัดได้จริง (ตัวอย่าง ÷ เวลา) ไม่ใช่ค่าที่ตั้ง · ควรใกล้ 1000
//   fifo_ovf  จำนวนครั้งที่ FIFO ล้นในคาบนี้ · ควรเป็น 0
//   dup       ตัวอย่างที่ซ้ำกับตัวก่อนหน้าทุกแกน · ถ้าสูง = ได้ค่าซ้ำ (กับดัก accel 1 kHz)
//
// ⚠️ ข้อมูลจาก MPU6050 ใช้พิสูจน์ว่าระบบไหลถึง dashboard เท่านั้น ห้ามใช้เทรน/ตั้งเกณฑ์
//    (คนละเซ็นเซอร์ คนละแบนด์วิดท์กับ ADXL345)
#include <stdio.h>
#include <string.h>
#include <inttypes.h>
#include <math.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "nvs_flash.h"
#include "config.h"
#include "sensor.h"
#include "i2c_scan.h"
#include "net.h"
#include "espnow_link.h"

static const char *TAG = "poc";
static float s_x[WINDOW_N], s_y[WINDOW_N], s_z[WINDOW_N];
static accel_sample_t s_chunk[SENSOR_MAX_CHUNK];

// rms ของส่วนที่แกว่ง (ลบค่าเฉลี่ยก่อน · หาร N) — นิยามเดียวกับ lowband.py
static float ac_rms(const float *v, int n)
{
    double mean = 0;
    for (int i = 0; i < n; i++) mean += v[i];
    mean /= n;
    double ss = 0;
    for (int i = 0; i < n; i++) { double d = v[i] - mean; ss += d * d; }
    return (float)sqrt(ss / n);
}

static void halt(void)
{
    while (1) vTaskDelay(portMAX_DELAY);
}

void app_main(void)
{
    esp_err_t r = nvs_flash_init();     // WiFi ต้องใช้ NVS
    if (r == ESP_ERR_NVS_NO_FREE_PAGES || r == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        r = nvs_flash_init();
    }
    ESP_ERROR_CHECK(r);

    int sda = MPU_SDA_PIN, scl = MPU_SCL_PIN;
    uint8_t addr = MPU_ADDR;
    if (sda < 0 || scl < 0) {
        ESP_LOGW(TAG, "I2C pins unknown -> scanning (takes a few seconds)");
        i2c_scan_find(&sda, &scl, &addr);
        halt();     // ใส่ขาใน config.h แล้ว build ใหม่ · ไม่วิ่งต่อด้วยขาที่สแกนได้เพื่อให้ค่าถูกจดไว้ในโค้ด
    }

    if (sensor_init(sda, scl, addr) != ESP_OK) {
        ESP_LOGE(TAG, "sensor init failed — check pins in config.h");
        halt();
    }
    ESP_LOGI(TAG, "%s on SDA=%d SCL=%d addr=0x%02x", sensor_name(), sda, scl, addr);

    net_start();
#if SEND_VIA_ESPNOW
    espnow_link_start();
#endif

    int fill = 0;
    bool have_window = false;
    float rms_x = 0, rms_y = 0, rms_z = 0;
    accel_sample_t prev = {NAN, NAN, NAN};
    uint32_t seq = 0, period_samples = 0, period_ovf = 0, period_dup = 0, i2c_err = 0;
    int64_t t0 = esp_timer_get_time();
    int64_t next_pub = t0 + (int64_t)PUBLISH_PERIOD_S * 1000000;

    while (1) {
        uint32_t ovf = 0;
        int n = sensor_read(s_chunk, SENSOR_MAX_CHUNK, &ovf);
        if (n < 0) { i2c_err++; n = 0; }
        if (ovf) { period_ovf += ovf; fill = 0; }      // ตัวอย่างหาย → ทิ้งหน้าต่างที่ค้างอยู่

        for (int i = 0; i < n; i++) {
            const accel_sample_t *s = &s_chunk[i];
            if (s->x == prev.x && s->y == prev.y && s->z == prev.z) period_dup++;
            prev = *s;
            s_x[fill] = s->x; s_y[fill] = s->y; s_z[fill] = s->z;
            if (++fill == WINDOW_N) {
                rms_x = ac_rms(s_x, WINDOW_N);
                rms_y = ac_rms(s_y, WINDOW_N);
                rms_z = ac_rms(s_z, WINDOW_N);
                have_window = true;
                fill = 0;
            }
        }
        period_samples += n;

        int64_t now = esp_timer_get_time();
        if (now >= next_pub) {
            float fs = period_samples / ((now - t0) / 1e6f);
            seq++;
            // อ่านอุณหภูมิไม่ได้ → ไม่ส่งคีย์นั้นเลย (printf ของ NAN ได้ "nan" ซึ่งไม่ใช่ JSON)
            char temp[24] = "";
            float tc = sensor_temp_c();
            if (!isnan(tc)) snprintf(temp, sizeof temp, ",\"temp_c\":%.2f", tc);
            char vals[256], payload[320];
            snprintf(vals, sizeof vals,
                     "{\"seq\":%" PRIu32 ",\"rms_x\":%.5f,\"rms_y\":%.5f,\"rms_z\":%.5f"
                     "%s,\"fs_hz\":%.1f,\"fifo_ovf\":%" PRIu32 ",\"dup\":%" PRIu32 "}",
                     seq, rms_x, rms_y, rms_z, temp, fs, period_ovf, period_dup);
            int64_t ts = net_time_ms();
            if (ts) snprintf(payload, sizeof payload, "{\"ts\":%" PRId64 ",\"values\":%s}", ts, vals);
            else    snprintf(payload, sizeof payload, "%s", vals);

            if (!have_window) {
                ESP_LOGW(TAG, "no complete window yet, skip publish");
            }
#if SEND_VIA_ESPNOW
            // ok/fail ของรอบนี้มาทีหลังใน send cb → ตัวเลขที่พิมพ์คือของรอบก่อนๆ (เหมือน acked ของ MQTT)
            else if (espnow_link_send(payload, strlen(payload))) {
                ESP_LOGI(TAG, "espnow %s | sent %" PRIu32 " ok %" PRIu32 " fail %" PRIu32 " i2c_err %" PRIu32,
                         vals, espnow_link_sent(), espnow_link_ok(), espnow_link_fail(), i2c_err);
            } else {
                ESP_LOGW(TAG, "espnow not sent %s", vals);
            }
#else
            else if (net_publish_telemetry(payload)) {
                ESP_LOGI(TAG, "pub %s | sent %" PRIu32 " acked %" PRIu32 " i2c_err %" PRIu32,
                         vals, net_sent(), net_acked(), i2c_err);
            } else {
                ESP_LOGW(TAG, "not published (MQTT not connected) %s", vals);
            }
#endif
            period_samples = period_ovf = period_dup = 0;
            t0 = now;
            next_pub += (int64_t)PUBLISH_PERIOD_S * 1000000;
        }
        vTaskDelay(pdMS_TO_TICKS(20));      // 20 ms × 1 kHz = ~20 ชุด ห่างจาก FIFO เต็ม (170) มาก
    }
}
