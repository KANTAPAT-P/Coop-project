#pragma once
#include <stdbool.h>
#include <stdint.h>

// ไล่ลองคู่ขา SDA/SCL ที่ปลอดภัยบน ESP32-WROOM-32 จนกว่าจะเจออุปกรณ์ที่ 0x68 หรือ 0x69
// ใช้เพราะไม่มีผังวงจรของบอร์ดเขียว · คืน true ถ้าเจอ
bool i2c_scan_find(int *sda, int *scl, uint8_t *addr);
