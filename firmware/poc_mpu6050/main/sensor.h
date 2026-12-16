#pragma once
// ส่วนติดต่อเซ็นเซอร์ — แยกไว้ให้เปลี่ยน MPU6050 (PoC) เป็น ADXL345 (ของจริง) ได้ด้วยการเปลี่ยนไฟล์ .c ไฟล์เดียว
#include <stdint.h>
#include "esp_err.h"

typedef struct {
    float x, y, z;      // หน่วย g
} accel_sample_t;

#define SENSOR_MAX_CHUNK 170    // FIFO ของ MPU6050 1024 ไบต์ = 170 ชุด × 6 ไบต์

esp_err_t sensor_init(int sda, int scl, uint8_t addr);

// อ่านตัวอย่างที่ค้างใน FIFO ทั้งหมด (ไม่เกิน max) · คืนจำนวนที่ได้ · -1 = I2C ผิดพลาด
// *overflow เพิ่มขึ้นเมื่อ FIFO ล้น (ตัวอย่างหายไปแล้ว → ผู้เรียกต้องทิ้งหน้าต่างที่กำลังเก็บ)
int sensor_read(accel_sample_t *out, int max, uint32_t *overflow);

float sensor_temp_c(void);      // อุณหภูมิของตัวชิปเซ็นเซอร์ ไม่ใช่ของพัดลม
const char *sensor_name(void);
