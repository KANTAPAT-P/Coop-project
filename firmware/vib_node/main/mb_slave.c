// Modbus slave ฝั่ง ESP32 — ดู mb_slave.h
//
// ตัดเฟรมยังไง: Modbus RTU แบ่งเฟรมด้วย "ช่วงเงียบ ≥ 3.5 ตัวอักษร" ไม่มีตัวอักษรบอกต้น/ท้าย
//   → ตั้ง RX timeout ของ UART = 3 ตัวอักษร · ไดรเวอร์ส่ง event UART_DATA พร้อม timeout_flag
//     เมื่อสายเงียบครบ = จบเฟรม · ระหว่างนั้นสะสมไบต์ไว้ (เฟรมยาวอาจมาหลาย event)
//
// 🚨 บัสเดียวกับ PZEM (D20): จะเห็นคำขอ/คำตอบของ ID 1 ตลอด → ไม่ใช่ error (MB_IGNORE_OTHER)
//    แต่ถ้า PZEM ตอบเร็วกว่า 3 ตัวอักษรหลังคำขอ สองเฟรมจะติดกัน → CRC ผิด → นับใน rx_err
//    rx_err จึงอาจขึ้นเล็กน้อยทั้งที่สายปกติ ⬜ ดูค่าจริงตอนต่อบัส
#include "mb_slave.h"

#include <string.h>
#include "driver/gpio.h"
#include "driver/uart.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "nvs.h"
#include "nvs_flash.h"
#include "config.h"
#include "modbus_rtu.h"

static const char *TAG = "mb";
static SemaphoreHandle_t s_lock;
static QueueHandle_t s_evq;
static uint8_t s_id;
static volatile uint32_t s_rx_err;
static uint64_t s_now_ms;           // เวลาที่ backend ใช้ (ตั้งก่อนเรียก mb_process ทุกครั้ง)

static const int BAUDS[4] = { 9600, 19200, 38400, 115200 };

void mb_lock(void) { xSemaphoreTake(s_lock, portMAX_DELAY); }
void mb_unlock(void) { xSemaphoreGive(s_lock); }
uint32_t mb_rx_err(void) { return s_rx_err; }

// ---------------------------------------------------------------- backend: ต่อ modbus_rtu เข้ากับ regmap
static uint8_t be_ri(void *c, uint16_t a, uint16_t n, uint16_t *o) { (void)c; return rm_read_input(a, n, o, s_now_ms); }
static uint8_t be_rh(void *c, uint16_t a, uint16_t n, uint16_t *o) { (void)c; return rm_read_holding(a, n, o); }
static uint8_t be_wh(void *c, uint16_t a, uint16_t n, const uint16_t *v) { (void)c; return rm_write_holding(a, n, v, s_now_ms); }
static const mb_backend_t BE = { be_ri, be_rh, be_wh, NULL };

// ---------------------------------------------------------------- NVS
// อ่านค่าตั้งจาก NVS namespace "vib" → ตรวจช่วง (ผิด = ค่าเริ่มต้น) → นับรอบบูต +1 แล้วบันทึก
void mb_settings_load(rm_settings_t *s, uint16_t *boot_count)
{
    s->slave_id = MB_DEFAULT_ID;
    s->baud_code = MB_DEFAULT_BAUD_CODE;
    s->parity = 0;
    *boot_count = 0;
    esp_err_t r = nvs_flash_init();
    // พื้นที่ NVS เต็ม / รูปแบบเก่า → ล้างแล้วเริ่มใหม่ (ค่าตั้งกลับเป็นค่าเริ่มต้น)
    if (r == ESP_ERR_NVS_NO_FREE_PAGES || r == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        nvs_flash_erase();
        r = nvs_flash_init();
    }
    nvs_handle_t h;
    if (r != ESP_OK || nvs_open("vib", NVS_READWRITE, &h) != ESP_OK) {
        ESP_LOGW(TAG, "NVS ใช้ไม่ได้ → ใช้ค่าเริ่มต้น");
        return;
    }
    uint8_t id, baud, par;
    uint16_t boots = 0;
    // แต่ละค่าใช้ได้เฉพาะเมื่ออ่านสำเร็จและอยู่ในช่วง
    if (nvs_get_u8(h, "id", &id) == ESP_OK && id >= 1 && id <= 247) s->slave_id = id;
    if (nvs_get_u8(h, "baud", &baud) == ESP_OK && baud <= 3) s->baud_code = baud;
    if (nvs_get_u8(h, "par", &par) == ESP_OK && par <= 1) s->parity = par;
    nvs_get_u16(h, "boots", &boots);
    *boot_count = ++boots;
    nvs_set_u16(h, "boots", boots);
    nvs_commit(h);
    nvs_close(h);
}

// บันทึกค่าตั้งที่ master เขียนไว้ (command 1)
static void settings_save(const rm_settings_t *s)
{
    nvs_handle_t h;
    if (nvs_open("vib", NVS_READWRITE, &h) != ESP_OK) return;
    nvs_set_u8(h, "id", s->slave_id);
    nvs_set_u8(h, "baud", s->baud_code);
    nvs_set_u8(h, "par", s->parity);
    nvs_commit(h);
    nvs_close(h);
}

// ---------------------------------------------------------------- จัดการหนึ่งเฟรม
// ถือ lock → ให้ modbus_rtu จัดการ → หยิบงานค้าง → ปล่อย lock → ส่งคำตอบ → ทำงานค้าง (รีบูต) หลังคำตอบออกจากสายแล้ว
static void handle_frame(const uint8_t *f, size_t n)
{
    static uint8_t resp[MB_FRAME_MAX];
    size_t rn = 0;
    rm_settings_t st;
    s_now_ms = (uint64_t)(esp_timer_get_time() / 1000);
    mb_lock();
    mb_result_t r = mb_process(f, n, s_id, &BE, resp, &rn);
    rm_action_t act = rm_take_action(&st);
    mb_unlock();

    if (r == MB_BAD_FRAME) s_rx_err++;
    if (r == MB_REPLY) uart_write_bytes(MB_UART, resp, rn);
    // รีบูตต้องรอให้คำตอบออกจากสายครบก่อน ไม่งั้น master เห็นเป็น timeout ทั้งที่คำสั่งสำเร็จ
    if (act != RM_ACT_NONE) {
        uart_wait_tx_done(MB_UART, pdMS_TO_TICKS(200));
        if (act == RM_ACT_SAVE_REBOOT) {
            settings_save(&st);
            ESP_LOGW(TAG, "บันทึกค่าตั้ง ID %u · baud code %u · parity %u แล้วรีบูต", st.slave_id, st.baud_code, st.parity);
        } else {
            ESP_LOGW(TAG, "master สั่งรีบูต");
        }
        vTaskDelay(pdMS_TO_TICKS(50));
        esp_restart();
    }
}

// ---------------------------------------------------------------- task
// วนรอ event ของ UART: ข้อมูลเข้ามา → สะสมลงเฟรม · สายเงียบครบ (timeout_flag) → จัดการเฟรม
static void mb_task(void *arg)
{
    static uint8_t frame[MB_FRAME_MAX];
    size_t len = 0;
    bool overflow = false;          // เฟรมนี้ยาวเกินบัฟเฟอร์ → ทิ้งทั้งเฟรมตอนจบ
    uart_event_t ev;
    for (;;) {
        if (!xQueueReceive(s_evq, &ev, portMAX_DELAY)) continue;
        switch (ev.type) {
        case UART_DATA: {
            size_t want = ev.size;
            // อ่านทุกไบต์ที่ event บอก · ที่เกินบัฟเฟอร์อ่านทิ้ง (ต้องดึงออกจากไดรเวอร์ ไม่งั้นค้างไปปนเฟรมหน้า)
            while (want > 0) {
                uint8_t junk[32];
                size_t room = sizeof frame - len;
                uint8_t *dst = room ? &frame[len] : junk;
                size_t take = room ? (want < room ? want : room) : (want < sizeof junk ? want : sizeof junk);
                int k = uart_read_bytes(MB_UART, dst, take, 0);
                if (k <= 0) break;
                if (room) len += (size_t)k; else overflow = true;
                want -= (size_t)k;
            }
            if (ev.timeout_flag) {          // สายเงียบครบ 3 ตัวอักษร = จบเฟรม
                if (overflow) s_rx_err++;
                else if (len > 0) handle_frame(frame, len);
                len = 0;
                overflow = false;
            }
            break;
        }
        case UART_FIFO_OVF:
        case UART_BUFFER_FULL:
            // ไดรเวอร์ล้น (task ถูกขวางนานเกิน) → ข้อมูลขาดกลางเฟรม ทิ้งหมดแล้วเริ่มใหม่
            uart_flush_input(MB_UART);
            xQueueReset(s_evq);
            len = 0;
            overflow = false;
            s_rx_err++;
            break;
        default:                            // frame/parity error ฯลฯ → เฟรมนั้นจะ CRC ผิดเอง ไม่ต้องนับซ้ำ
            break;
        }
    }
}

// ตั้ง UART (baud · parity จากค่าตั้ง) → ขา TX/RX (+ DE ถ้าตัวแปลงต้องสลับทิศเอง) → timeout 3 ตัวอักษร → เริ่ม task
esp_err_t mb_slave_start(const rm_settings_t *s)
{
    s_lock = xSemaphoreCreateMutex();
    s_id = s->slave_id;
    uart_config_t uc = {
        .baud_rate = BAUDS[s->baud_code <= 3 ? s->baud_code : 0],
        .data_bits = UART_DATA_8_BITS,
        .parity = s->parity ? UART_PARITY_EVEN : UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    esp_err_t err;
    if ((err = uart_driver_install(MB_UART, 512, 0, 16, &s_evq, 0)) != ESP_OK) return err;
    if ((err = uart_param_config(MB_UART, &uc)) != ESP_OK) return err;
    if ((err = uart_set_pin(MB_UART, PIN_MB_TX, PIN_MB_RX, PIN_MB_DE, UART_PIN_NO_CHANGE)) != ESP_OK) return err;
    // ตัวแปลงแบบมีขา DE/RE → ให้ฮาร์ดแวร์ UART คุมขา RTS เป็น DE (สลับกลับเป็นรับเมื่อส่งไบต์สุดท้ายเสร็จ)
    // ตัวแปลงแบบสลับทิศอัตโนมัติ (PIN_MB_DE = -1) → โหมด UART ธรรมดา
    if (PIN_MB_DE >= 0 && (err = uart_set_mode(MB_UART, UART_MODE_RS485_HALF_DUPLEX)) != ESP_OK) return err;
    // ตอนตัวแปลงกำลังส่ง ขา RO ของมันลอย → pull-up กันอ่านได้ไบต์ขยะ
    gpio_pullup_en(PIN_MB_RX);
    if ((err = uart_set_rx_timeout(MB_UART, 3)) != ESP_OK) return err;
    xTaskCreatePinnedToCore(mb_task, "mb", 4096, NULL, MB_PRIO, NULL, MB_CORE);
    ESP_LOGI(TAG, "Modbus slave ID %u · %d baud · parity %s · TX=%d RX=%d DE=%d",
             s_id, uc.baud_rate, s->parity ? "even" : "none", PIN_MB_TX, PIN_MB_RX, PIN_MB_DE);
    return ESP_OK;
}
