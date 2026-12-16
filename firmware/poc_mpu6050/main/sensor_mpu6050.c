// MPU6050 ผ่าน I2C 400 kHz · accel ±2 g · ODR 1 kHz · อ่านผ่าน FIFO
//
// 🚨 กับดักของชิปนี้: accel อัปเดตได้สูงสุด 1 kHz แม้ตั้ง sample rate สูงกว่านั้นได้ (gyro ไปถึง 8 kHz)
//    → ถ้าตั้งเกิน จะได้ค่า accel ซ้ำเดิมหลายตัวติดกัน สเปกตรัมผิดเงียบๆ
//    ที่นี่ตั้ง DLPF_CFG = 1 (internal rate 1 kHz) + SMPLRT_DIV = 0 → 1 kHz พอดี
//    และ app_main นับค่าซ้ำติดกัน (`dup`) ไว้ตรวจอีกชั้น
#include "sensor.h"
#include <math.h>
#include "driver/i2c_master.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#define REG_SMPLRT_DIV    0x19
#define REG_CONFIG        0x1A
#define REG_ACCEL_CONFIG  0x1C
#define REG_FIFO_EN       0x23
#define REG_INT_ENABLE    0x38
#define REG_INT_STATUS    0x3A
#define REG_TEMP_OUT_H    0x41
#define REG_USER_CTRL     0x6A
#define REG_PWR_MGMT_1    0x6B
#define REG_FIFO_COUNT_H  0x72
#define REG_FIFO_R_W      0x74
#define REG_WHO_AM_I      0x75

#define LSB_PER_G         16384.0f      // ±2 g
#define FIFO_SIZE         1024

static const char *TAG = "mpu6050";
static i2c_master_bus_handle_t s_bus;
static i2c_master_dev_handle_t s_dev;
static uint8_t s_buf[6 * SENSOR_MAX_CHUNK];

static esp_err_t wr(uint8_t reg, uint8_t val)
{
    uint8_t b[2] = {reg, val};
    return i2c_master_transmit(s_dev, b, sizeof b, 50);
}

static esp_err_t rd(uint8_t reg, uint8_t *out, size_t n)
{
    return i2c_master_transmit_receive(s_dev, &reg, 1, out, n, 100);
}

static void fifo_reset(void)
{
    wr(REG_USER_CTRL, 0x04);            // FIFO_RESET (FIFO_EN ปิดชั่วคราว)
    vTaskDelay(pdMS_TO_TICKS(1));
    wr(REG_USER_CTRL, 0x40);            // FIFO_EN
}

esp_err_t sensor_init(int sda, int scl, uint8_t addr)
{
    i2c_master_bus_config_t bus_cfg = {
        .i2c_port = I2C_NUM_0,
        .sda_io_num = sda,
        .scl_io_num = scl,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,
    };
    esp_err_t r = i2c_new_master_bus(&bus_cfg, &s_bus);
    if (r != ESP_OK) return r;

    i2c_device_config_t dev_cfg = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = addr,
        .scl_speed_hz = 400000,
    };
    r = i2c_master_bus_add_device(s_bus, &dev_cfg, &s_dev);
    if (r != ESP_OK) return r;

    if ((r = wr(REG_PWR_MGMT_1, 0x80)) != ESP_OK) {      // device reset
        ESP_LOGE(TAG, "no ACK at 0x%02x — wrong pins/address or bad solder", addr);
        return r;
    }
    vTaskDelay(pdMS_TO_TICKS(100));
    wr(REG_PWR_MGMT_1, 0x01);           // ตื่น · นาฬิกาจาก PLL ของ gyro X (นิ่งกว่า oscillator ภายใน)
    vTaskDelay(pdMS_TO_TICKS(10));

    uint8_t who = 0;
    rd(REG_WHO_AM_I, &who, 1);
    if (who == 0x68) {
        ESP_LOGI(TAG, "WHO_AM_I = 0x68 OK");
    } else {
        // ชิปเลียนแบบ / รุ่นใกล้เคียง (MPU6500 = 0x70 ฯลฯ) อาจทำงานต่างจาก datasheet
        ESP_LOGW(TAG, "WHO_AM_I = 0x%02x (expected 0x68) — clone or different chip, continuing", who);
    }

    wr(REG_CONFIG, 0x01);               // DLPF_CFG=1: accel BW ~184 Hz · internal rate 1 kHz
    wr(REG_SMPLRT_DIV, 0x00);           // 1 kHz / (1+0)
    wr(REG_ACCEL_CONFIG, 0x00);         // ±2 g
    wr(REG_INT_ENABLE, 0x10);           // FIFO_OFLOW → ให้บิตใน INT_STATUS ทำงาน
    wr(REG_FIFO_EN, 0x08);              // เก็บเฉพาะ accel ลง FIFO (6 ไบต์ต่อชุด)
    fifo_reset();
    uint8_t st;
    rd(REG_INT_STATUS, &st, 1);         // อ่านทิ้งเพื่อล้างสถานะเก่า
    return ESP_OK;
}

int sensor_read(accel_sample_t *out, int max, uint32_t *overflow)
{
    uint8_t st = 0, c[2];
    if (rd(REG_INT_STATUS, &st, 1) != ESP_OK) return -1;   // อ่านแล้วบิตถูกล้าง
    if (rd(REG_FIFO_COUNT_H, c, 2) != ESP_OK) return -1;
    int count = (c[0] << 8) | c[1];

    // FIFO ล้น = ตัวอย่างหายไปแล้ว และข้อมูลที่เหลืออาจเลื่อนแนว 6 ไบต์ → ทิ้งทั้งหมดแล้วเริ่มใหม่
    if ((st & 0x10) || count >= FIFO_SIZE - 6) {
        (*overflow)++;
        fifo_reset();
        return 0;
    }
    int n = count / 6;
    if (n > max) n = max;
    if (n > SENSOR_MAX_CHUNK) n = SENSOR_MAX_CHUNK;
    if (n == 0) return 0;
    if (rd(REG_FIFO_R_W, s_buf, (size_t)n * 6) != ESP_OK) return -1;

    for (int i = 0; i < n; i++) {
        const uint8_t *p = &s_buf[i * 6];
        out[i].x = (int16_t)((p[0] << 8) | p[1]) / LSB_PER_G;
        out[i].y = (int16_t)((p[2] << 8) | p[3]) / LSB_PER_G;
        out[i].z = (int16_t)((p[4] << 8) | p[5]) / LSB_PER_G;
    }
    return n;
}

float sensor_temp_c(void)
{
    uint8_t t[2];
    if (rd(REG_TEMP_OUT_H, t, 2) != ESP_OK) return NAN;
    return (int16_t)((t[0] << 8) | t[1]) / 340.0f + 36.53f;
}

const char *sensor_name(void) { return "MPU6050"; }
