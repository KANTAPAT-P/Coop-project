#pragma once
// ไดรเวอร์ ADXL345 ผ่าน SPI 4 สาย (โมดูล GY-291) — อ่านแบบ FIFO stream + ขา INT1 (watermark)
//
// ค่าคงที่ทั้งหมดมาจาก datasheet ADXL345 (Analog Devices) ตามความจำ · ⬜ ยืนยันกับ datasheet Rev. G
// ก่อนอ้างในรายงาน: แผนที่ register · SPI mode 3 ≤ 5 MHz · 3.9 mg/LSB · ช่วงค่าของ self-test
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

#define ADXL345_DEVID_VALUE   0xE5
#define ADXL345_FIFO_MAX      33        // FIFO 32 ช่อง + register ข้อมูลอีก 1 ชุด
#define ADXL345_LSB_G         0.0039f   // full resolution: ขั้นเท่ากันทุกช่วง (typ.)
#define ADXL345_RAW_MAX       4095      // full resolution ±16 g = 13 บิต
#define ADXL345_RAW_MIN       (-4096)

// รหัสอัตราสุ่มใน BW_RATE (บิต 3:0) · ปิด LOW_POWER เสมอ (low power มี noise สูงกว่า)
#define ADXL345_RATE_3200     0x0F
#define ADXL345_RATE_1600     0x0E
#define ADXL345_RATE_100      0x0A

// บิตใน INT_SOURCE (ตั้งตามเหตุการณ์ "ไม่ว่าจะเปิดใน INT_ENABLE หรือไม่" ⬜ ยืนยัน)
#define ADXL345_INT_DATA_READY 0x80
#define ADXL345_INT_WATERMARK  0x02
#define ADXL345_INT_OVERRUN    0x01

typedef struct {
    int16_t x, y, z;    // LSB · คูณ ADXL345_LSB_G ได้ g
} adxl345_raw_t;

typedef struct {
    int host;           // SPI2_HOST
    int pin_cs, pin_mosi, pin_sclk, pin_miso;
    int clock_hz;       // ≤ 5 MHz · datasheet แนะนำ ≥ 2 MHz เมื่อ ODR 1,600/3,200 Hz
} adxl345_bus_t;

esp_err_t adxl345_open(const adxl345_bus_t *bus);

esp_err_t adxl345_read_reg(uint8_t reg, uint8_t *val);
esp_err_t adxl345_write_reg(uint8_t reg, uint8_t val);

// เขียนแล้วอ่านกลับมาเทียบ · ไม่ตรง = ESP_ERR_INVALID_RESPONSE
// (สาย MISO ขาด/สลับ จะอ่านได้ค่าคงที่ 0x00 หรือ 0xFF → จับได้ที่นี่ ไม่ใช่ไปโผล่เป็นสัญญาณแปลกๆ)
esp_err_t adxl345_write_verify(uint8_t reg, uint8_t val);

// อ่าน DEVID (register 0x00) · ต่อถูกต้องได้ 0xE5
uint8_t adxl345_devid(void);

// วัดผล self-test: เฉลี่ยตอนปิด/เปิดแรงทดสอบภายในชิป แล้วคืนผลต่างเป็น g ต่อแกน
// ต้องเรียกตอนยังไม่เริ่ม stream (ใช้ ODR 100 Hz · FIFO bypass) · ⚠️ ห้ามแตะ/เขย่าเซ็นเซอร์ระหว่างวัด
esp_err_t adxl345_self_test(float delta_g[3], int n_avg);

// ตั้ง full resolution ±16 g · อัตราสุ่ม rate_code · FIFO แบบ stream · watermark → INT1 (push-pull active high)
// แล้วเข้าโหมดวัด · ทุก register ถูกอ่านกลับมาตรวจ
esp_err_t adxl345_start_stream(uint8_t rate_code, uint8_t watermark);
esp_err_t adxl345_standby(void);

// อ่าน INT_SOURCE ก่อน (เก็บบิต overrun) แล้วอ่าน FIFO ทุกช่องที่ค้างอยู่ (ไม่เกิน max)
// คืนจำนวนตัวอย่างที่ได้ · -1 = SPI ผิดพลาด · *entries = ค่า Entries ที่ FIFO_STATUS รายงานตอนเริ่มอ่าน
int adxl345_drain(adxl345_raw_t *out, int max, uint8_t *int_source, int *entries);
