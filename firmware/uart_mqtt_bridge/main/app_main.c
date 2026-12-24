// ESP32 ตัวส่งต่อ (M2) — UART → MQTT → ThingsBoard
//
// บทบาท: "โมเด็ม" ของ M1W เท่านั้น ไม่ประเมินอะไร (ตัวประเมิน = Edge AI อยู่บน M1W)
// เพราะ ESP8285 ในโมดูล M1W ใช้ WiFi ไม่ได้ (docs/poc-integration-plan.md หัวข้อ 4.2–4.3)
//
// โปรโตคอลบนสาย (UART2 · 115200 8N1 · ทุกบรรทัดจบด้วย '\n' · '\r' ถูกข้าม)
//   M1W → ESP32
//     {...}          JSON object หนึ่งก้อน = telemetry หนึ่งชุด
//                    - ไม่มีคีย์ "ts"  → ใส่ {"ts":<เวลาที่ ESP32 รับบรรทัดนี้>,"values":{...}}
//                                       (ถ้ายังไม่ sync NTP ไม่ใส่ ThingsBoard ประทับเวลาตอนรับแทน)
//                    - มีคีย์ "ts"     → ผู้ส่งต้องใช้รูป {"ts":ms,"values":{...}} เอง
//                    GATEWAY_MODE 1 (config.h): แยกคีย์ก่อนส่ง — OWN_KEY_PREFIX ("m1w_") → device ตัวเอง (bridge-01)
//                                    ที่เหลือ → v1/gateway/telemetry {"fan01":[{"ts":..,"values":{..}}]} (route.c)
//                    GATEWAY_MODE 0: ทั้งบรรทัดเข้า v1/devices/me/telemetry ตามเดิม
//     TIME?          ขอเวลาจริง
//     PING           ทดสอบสาย
//   ESP32 → M1W
//     OK <n>         ส่งเข้าคิว MQTT แล้ว · n = ลำดับบรรทัดที่รับได้ทั้งหมด
//     ERR <เหตุผล>   json:<ชนิด> (line_check หรือ route: shape · empty · too_many_keys · no_room) · long · partial · offline
//     TIME <ms>      เวลาจริง UTC (ตอบ TIME? และส่งเองทุก TIME_PUSH_PERIOD_S)
//     PONG
//     READY          บูตเสร็จ + ลองต่อเน็ตแล้ว (ต่อได้หรือไม่ ดู OK / ERR offline ของบรรทัดถัดไป)
//     SENS <json>    ข้อมูลเซ็นเซอร์ที่รับมาทาง ESP-NOW จากบอร์ดเขียว (ESPNOW_FORWARD_TO_LINK=1 เท่านั้น)
//                    json = payload ของบอร์ดเขียวตามเดิม ({...} หรือ {"ts":ms,"values":{...}}) ผ่าน line_check แล้ว
//                    ⚠️ ไม่มีคำตอบกลับ (M1W ไม่ต้องตอบ OK) · ข้อความเดียวกันอาจมาซ้ำ ตรวจด้วย "seq"
//
// ⚠️ "OK" = เข้าคิว MQTT แล้ว ยังไม่ใช่ broker ตอบรับ · ดู bridge_acked เทียบ bridge_sent ในสถานะ (บทเรียน QoS 1 ใน CLAUDE.md)
//    bridge_pub = จำนวนบรรทัดที่ตอบ OK · bridge_sent = จำนวน publish (โหมด gateway หนึ่งบรรทัด = 1–2 publish + สถานะเอง)
// ⚠️ ตอนไม่มีเน็ต บรรทัดถูกทิ้ง (ERR offline) ไม่ได้เก็บไว้ส่งทีหลัง · ⬜ ถ้าต้องการต้องทำคิวเอง
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <inttypes.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/uart.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "nvs_flash.h"
#include "config.h"
#include "line_check.h"
#include "net.h"
#include "espnow_rx.h"
#include "route.h"

static const char *TAG = "bridge";

// ตัวนับ — ส่งขึ้น ThingsBoard เป็นสถานะ และพิมพ์ใน log
static uint32_t s_rx, s_pub, s_err, s_drop;

// ตอบกลับ M1W หนึ่งบรรทัด (ใช้แบบ printf) · ต่อ '\n' ท้ายให้เอง
// ยาวเกินบัฟเฟอร์ 64 ไบต์ → ตัดท้ายทิ้ง แต่ยังจบด้วย '\n' เสมอ (อีกฝั่งอ่านทีละบรรทัด)
static void reply(const char *fmt, ...)
{
    char buf[64];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf, sizeof buf - 1, fmt, ap);
    va_end(ap);
    if (n < 0) return;                                  // จัดรูปข้อความไม่สำเร็จ → ไม่ส่งอะไรเลย
    if (n > (int)sizeof buf - 2) n = sizeof buf - 2;    // ยาวเกิน → ตัด เหลือที่ให้ '\n'
    buf[n++] = '\n';
    uart_write_bytes(LINK_UART_NUM, buf, n);
}

#if ESPNOW_ENABLE && ESPNOW_FORWARD_TO_LINK
// เขียนทั้งบรรทัดใน uart_write_bytes ครั้งเดียว — link_task ก็เขียนสายเดียวกัน
// (driver ล็อกต่อครั้งที่เรียก ถ้าแบ่งเป็นหลายครั้ง บรรทัดของสอง task อาจแทรกกันกลางบรรทัด)
// ส่งข้อมูลบอร์ดเขียวที่ได้ทาง ESP-NOW ต่อให้ M1W เป็นบรรทัด "SENS {...}" (espnow_rx.c เรียกฟังก์ชันนี้)
static void sens_to_link(const char *json, size_t len)
{
    static char buf[5 + 250 + 2];
    if (len > 250) return;      // ESP-NOW หนึ่งก้อนไม่เกิน 250 ไบต์ · ยาวกว่านี้ = ผิดปกติ ทิ้ง
    memcpy(buf, "SENS ", 5);
    memcpy(buf + 5, json, len);
    buf[5 + len] = '\n';
    uart_write_bytes(LINK_UART_NUM, buf, 6 + len);
}
#endif

// ส่ง "TIME <ms>" ให้ M1W ใช้ตั้งนาฬิกา · ยังไม่ sync NTP (เวลา = 0) → ไม่ส่ง
static void push_time(void)
{
    int64_t t = net_time_ms();
    if (t) reply("TIME %" PRId64, t);
}

// จัดการหนึ่งบรรทัดที่ M1W ส่งมา (ไม่รวม '\n')
//   PING / TIME?  → ตอบทันที
//   {...}         → ตรวจรูป JSON → (โหมด gateway) แยกคีย์ → publish ขึ้น ThingsBoard → ตอบ OK / ERR
static void handle_line(char *line, size_t len)
{
    line[len] = '\0';
    // คำสั่งควบคุม (ไม่นับเป็นข้อมูล ไม่เพิ่ม s_rx)
    if (strcmp(line, "PING") == 0) { reply("PONG"); return; }
    if (strcmp(line, "TIME?") == 0) {
        if (net_time_ms()) push_time(); else reply("ERR notime");
        return;
    }

    s_rx++;
    bool has_ts;
    line_result_t r = line_check(line, len, &has_ts);
    // รูปไม่ใช่ JSON object ที่ ThingsBoard รับ → ปฏิเสธ ไม่ปล่อยขยะขึ้นคลาวด์
    if (r != LINE_OK) {
        s_err++;
        reply("ERR json:%s", line_result_str(r));
        ESP_LOGW(TAG, "rx #%" PRIu32 " rejected (%s): %.80s", s_rx, line_result_str(r), line);
        return;
    }

#if GATEWAY_MODE
    // แยกคีย์: ข้อมูลการสั่น → device ลูก · OWN_KEY_PREFIX → gateway เอง (route.h)
    static char child[LINK_LINE_MAX + 2], own[LINK_LINE_MAX + 2];
    static char payload[LINK_LINE_MAX + 96];
    size_t cl, ol;
    int64_t ts;
    route_result_t rr = route_split(line, len, OWN_KEY_PREFIX, child, sizeof child, &cl,
                                    own, sizeof own, &ol, &ts);
    (void)has_ts;
    // แยกคีย์ไม่สำเร็จ (รูปผิด · คีย์เยอะเกิน · บัฟเฟอร์ไม่พอ) → ปฏิเสธทั้งบรรทัด
    if (rr != ROUTE_OK) {
        s_err++;
        reply("ERR json:%s", route_result_str(rr));
        ESP_LOGW(TAG, "rx #%" PRIu32 " rejected (route %s): %.80s", s_rx, route_result_str(rr), line);
        return;
    }
    if (!ts) ts = net_time_ms();   // ไม่มีเวลามาจาก M1W → เวลาที่ bridge รับ (0 = ยังไม่ sync → ThingsBoard ประทับเอง)

    // ส่งทั้งสองส่วนหรือไม่ส่งเลย: เช็คก่อนว่าต่ออยู่ · ถ้าส่วนหนึ่งเข้าคิวแล้วอีกส่วนไม่เข้า (หลุดกลางทาง)
    // ตอบ ERR offline ให้ M1W ส่งซ้ำทั้งบรรทัด · ส่วนที่ซ้ำมี ts + คีย์เดิม = ThingsBoard เขียนทับค่าเดิม
    bool ok = net_ready();
    // ส่วนของ device ลูก (fan01) มีคีย์อย่างน้อยหนึ่งตัว → ห่อเป็นรูป gateway API แล้ว publish
    if (ok && cl) {
        if (ts) snprintf(payload, sizeof payload, "{\"" CHILD_DEVICE "\":[{\"ts\":%" PRId64 ",\"values\":%s}]}", ts, child);
        else    snprintf(payload, sizeof payload, "{\"" CHILD_DEVICE "\":[%s]}", child);
        ok = net_publish("v1/gateway/telemetry", payload);
    }
    // ส่วนของ gateway เอง (คีย์ m1w_*) → เข้า device bridge-01 โดยตรง
    if (ok && ol) {
        if (ts) snprintf(payload, sizeof payload, "{\"ts\":%" PRId64 ",\"values\":%s}", ts, own);
        else    snprintf(payload, sizeof payload, "%s", own);
        ok = net_publish_telemetry(payload);
    }
    if (ok) {                   // ทุกส่วนเข้าคิว MQTT แล้ว
#else
    static char payload[LINK_LINE_MAX + 48];
    int64_t ts = has_ts ? 0 : net_time_ms();
    if (ts) snprintf(payload, sizeof payload, "{\"ts\":%" PRId64 ",\"values\":%s}", ts, line);
    else    snprintf(payload, sizeof payload, "%s", line);

    if (net_publish_telemetry(payload)) {
#endif
        s_pub++;
        reply("OK %" PRIu32, s_rx);
        ESP_LOGI(TAG, "rx #%" PRIu32 " -> pub (sent %" PRIu32 " acked %" PRIu32 "): %.100s",
                 s_rx, net_sent(), net_acked(), line);
    } else {                    // ไม่มีเน็ต / publish ไม่สำเร็จ → บอก M1W ให้ส่งซ้ำทีหลัง
        s_drop++;
        reply("ERR offline");
        ESP_LOGW(TAG, "rx #%" PRIu32 " dropped, MQTT not connected", s_rx);
    }
}

// ส่งตัวนับสถานะของ bridge ขึ้น device ตัวเอง (bridge-01) ทุก STATUS_PERIOD_S
// ใช้ดูว่าข้อมูลหายตรงไหน: rx (รับจาก M1W) → pub (เข้าคิว) → sent (publish จริง) → acked (broker ตอบรับ)
static void publish_status(int64_t now_us)
{
    char vals[320], payload[380];
    int n = snprintf(vals, sizeof vals,
             "{\"bridge_rx\":%" PRIu32 ",\"bridge_pub\":%" PRIu32 ",\"bridge_acked\":%" PRIu32
             ",\"bridge_err\":%" PRIu32 ",\"bridge_drop\":%" PRIu32 ",\"bridge_up_s\":%" PRId64
             ",\"bridge_rssi\":%d,\"bridge_sent\":%" PRIu32,
             s_rx, s_pub, net_acked(), s_err, s_drop, now_us / 1000000, net_rssi(), net_sent());
#if ESPNOW_ENABLE
    // +3 คีย์ × 288 ครั้ง/วัน × 30 ≈ 26k/เดือน
    n += snprintf(vals + n, sizeof vals - n,
             ",\"bridge_en_rx\":%" PRIu32 ",\"bridge_en_bad\":%" PRIu32 ",\"bridge_en_drop\":%" PRIu32,
             espnow_rx_count(), espnow_rx_bad(), espnow_rx_drop());
#endif
    snprintf(vals + n, sizeof vals - n, "}");
    int64_t ts = net_time_ms();
    if (ts) snprintf(payload, sizeof payload, "{\"ts\":%" PRId64 ",\"values\":%s}", ts, vals);
    else    snprintf(payload, sizeof payload, "%s", vals);
    bool ok = net_publish_telemetry(payload);
    ESP_LOGI(TAG, "status %s %s", ok ? "pub" : "(offline)", vals);
}

// task หลัก: อ่าน UART จาก M1W ทีละก้อน ประกอบเป็นบรรทัด แล้วส่งให้ handle_line()
// และทำงานตามรอบ: ส่งเวลา (TIME) · ส่งสถานะ
static void link_task(void *arg)
{
    static char line[LINK_LINE_MAX + 1];
    uint8_t chunk[128];
    size_t len = 0;
    bool too_long = false;
    int64_t last_byte = 0;
    int64_t next_time = esp_timer_get_time() + 5LL * 1000000;
    int64_t next_status = esp_timer_get_time() + (int64_t)STATUS_PERIOD_S * 1000000;

    while (1) {
        // รอไบต์ใหม่ไม่เกิน 20 ms · n = จำนวนไบต์ที่ได้ (0 = หมดเวลา ไม่มีอะไรมา)
        int n = uart_read_bytes(LINK_UART_NUM, chunk, sizeof chunk, pdMS_TO_TICKS(20));
        int64_t now = esp_timer_get_time();

        // ครึ่งบรรทัดที่ค้างนาน = อีกฝั่งรีเซ็ตกลางบรรทัด · ทิ้ง ไม่ให้ไปต่อกับบรรทัดถัดไปจนกลายเป็นขยะ
        if (n <= 0 && (len > 0 || too_long) && now - last_byte > (int64_t)LINK_LINE_GAP_MS * 1000) {
            s_err++;
            reply("ERR partial");
            ESP_LOGW(TAG, "partial line dropped (%u bytes, no newline)", (unsigned)len);
            len = 0;
            too_long = false;
        }

        // วนทีละไบต์: เก็บลง line[] จนเจอ '\n' แล้วส่งทั้งบรรทัดไปจัดการ
        for (int i = 0; i < n; i++) {
            char c = (char)chunk[i];
            last_byte = now;
            if (c == '\r') continue;           // ข้าม '\r' (เผื่ออีกฝั่งส่ง "\r\n")
            if (c == '\n') {                   // จบบรรทัด
                if (too_long) {                // บรรทัดนี้ยาวเกิน LINK_LINE_MAX → ทิ้งทั้งบรรทัด
                    s_rx++; s_err++;
                    reply("ERR long");
                    ESP_LOGW(TAG, "line longer than %d bytes dropped", LINK_LINE_MAX);
                } else if (len > 0) {          // บรรทัดว่างไม่ต้องทำอะไร
                    handle_line(line, len);
                }
                len = 0;
                too_long = false;
                continue;
            }
            if (too_long) continue;            // ยาวเกินแล้ว → ข้ามไบต์ที่เหลือจนกว่าจะเจอ '\n'
            if (len >= LINK_LINE_MAX) { too_long = true; continue; }   // เพิ่งเกินตอนนี้ → ตั้งธง
            line[len++] = c;
        }

        // ถึงรอบส่งเวลาให้ M1W (ปิดได้ด้วย TIME_PUSH_PERIOD_S = 0)
        if (TIME_PUSH_PERIOD_S > 0 && now >= next_time) {
            push_time();
            next_time = now + (int64_t)TIME_PUSH_PERIOD_S * 1000000;
        }
        // ถึงรอบส่งสถานะของ bridge
        if (now >= next_status) {
            publish_status(now);
            next_status = now + (int64_t)STATUS_PERIOD_S * 1000000;
        }
    }
}

// จุดเริ่ม: เตรียม NVS → เปิด UART ไป M1W → เริ่ม task ฟังสาย → ต่อ WiFi/MQTT → เริ่มรับ ESP-NOW → บอก READY
void app_main(void)
{
    esp_err_t r = nvs_flash_init();     // WiFi ต้องใช้ NVS
    // พื้นที่ NVS เต็ม / รูปแบบเก่า → ล้างแล้วเริ่มใหม่ (เก็บแค่ค่า WiFi ที่ไดรเวอร์สร้างเอง ไม่มีข้อมูลเราอยู่ในนั้น)
    if (r == ESP_ERR_NVS_NO_FREE_PAGES || r == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        r = nvs_flash_init();
    }
    ESP_ERROR_CHECK(r);

    uart_config_t uc = {
        .baud_rate = LINK_BAUD,
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    ESP_ERROR_CHECK(uart_driver_install(LINK_UART_NUM, 4096, 1024, 0, NULL, 0));
    ESP_ERROR_CHECK(uart_param_config(LINK_UART_NUM, &uc));
    ESP_ERROR_CHECK(uart_set_pin(LINK_UART_NUM, LINK_TX_PIN, LINK_RX_PIN, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE));
    ESP_LOGI(TAG, "link UART%d %d baud  RX=GPIO%d  TX=GPIO%d", LINK_UART_NUM, LINK_BAUD, LINK_RX_PIN, LINK_TX_PIN);

    // เริ่มฟังสายก่อนต่อเน็ต: ระหว่างรอ WiFi อีกฝั่งได้ "ERR offline" แทนความเงียบ
    xTaskCreate(link_task, "link", 6144, NULL, 5, NULL);
    net_start();
#if ESPNOW_ENABLE
#if ESPNOW_FORWARD_TO_LINK
    espnow_rx_start(sens_to_link);
#else
    espnow_rx_start(NULL);
#endif
#endif
    reply("READY");
    push_time();
}
