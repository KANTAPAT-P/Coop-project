// หาขา I2C ของ MPU6050 เมื่อไม่มีผังวงจร
//
// ขาที่ไม่ลอง (ESP32-WROOM-32):
//   0 · 2 · 12   strapping / ปุ่ม BOOT / LED — ดึงผิดตอนบูตแล้วบอร์ดไม่บูต
//   1 · 3        UART0 ไปชิป USB — ชนกับขาที่ชิปนั้นขับอยู่
//   6–11         ต่อกับแฟลชในโมดูล — แตะแล้วบอร์ดค้าง
//   34–39        รับเข้าอย่างเดียว ขับ SDA/SCL ไม่ได้
// ⚠️ ระหว่างสแกน ขาอื่นอาจถูกดึงต่ำชั่วขณะ (I2C เป็น open-drain) ถ้าขาใดต่อวงจร RELAY ไว้
//    รีเลย์อาจคลิก — ไม่ต้องต่ออะไรเข้าขั้วรีเลย์ระหว่างสแกน
#include "i2c_scan.h"
#include "driver/i2c_master.h"
#include "esp_log.h"

static const char *TAG = "i2c_scan";
static const int CAND[] = {21, 22, 4, 5, 13, 14, 15, 16, 17, 18, 19, 23, 25, 26, 27, 32, 33};
#define N_CAND (int)(sizeof CAND / sizeof CAND[0])

static bool open_bus(int sda, int scl, i2c_master_bus_handle_t *bus)
{
    i2c_master_bus_config_t cfg = {
        .i2c_port = I2C_NUM_0,
        .sda_io_num = sda,
        .scl_io_num = scl,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,
    };
    return i2c_new_master_bus(&cfg, bus) == ESP_OK;
}

bool i2c_scan_find(int *sda, int *scl, uint8_t *addr)
{
    esp_log_level_set("i2c.master", ESP_LOG_NONE);     // ขาที่ผิดทำให้ driver บ่นทุกครั้ง
    bool found = false;
    for (int i = 0; i < N_CAND && !found; i++) {
        for (int j = 0; j < N_CAND && !found; j++) {
            if (i == j) continue;
            i2c_master_bus_handle_t bus;
            if (!open_bus(CAND[i], CAND[j], &bus)) continue;
            for (uint8_t a = 0x68; a <= 0x69; a++) {
                if (i2c_master_probe(bus, a, 20) == ESP_OK) {
                    *sda = CAND[i]; *scl = CAND[j]; *addr = a;
                    found = true;
                    break;
                }
            }
            if (found) {
                // พิมพ์อุปกรณ์อื่นบนบัสเดียวกันด้วย เผื่อบอร์ดมีชิป I2C ตัวอื่น
                for (uint8_t a = 0x08; a < 0x78; a++) {
                    if (i2c_master_probe(bus, a, 20) == ESP_OK) ESP_LOGI(TAG, "  device at 0x%02x", a);
                }
            }
            i2c_del_master_bus(bus);
        }
    }
    esp_log_level_set("i2c.master", ESP_LOG_WARN);
    if (found) {
        ESP_LOGW(TAG, "FOUND: SDA=GPIO%d SCL=GPIO%d addr=0x%02x", *sda, *scl, *addr);
        ESP_LOGW(TAG, "-> put these in main/config.h (MPU_SDA_PIN / MPU_SCL_PIN / MPU_ADDR) and rebuild");
    } else {
        ESP_LOGE(TAG, "no device at 0x68/0x69 on any candidate pin pair");
    }
    return found;
}
