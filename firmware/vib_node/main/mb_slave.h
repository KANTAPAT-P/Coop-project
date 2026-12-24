#pragma once
// Modbus slave ฝั่ง ESP32 — UART + RS485 + ตัดเฟรม + NVS (ส่วนที่ผูกกับ ESP-IDF)
// ตรรกะโปรโตคอลอยู่ใน modbus_rtu.c · ภาพ register อยู่ใน regmap.c (สองไฟล์นั้นทดสอบบนโน้ตบุ๊กได้)
#include <stdint.h>
#include "esp_err.h"
#include "regmap.h"

// เปิด NVS · อ่านค่าตั้ง (ไม่มี/ผิดช่วง → ค่าเริ่มต้น ID 2 · 9,600 · none) · เพิ่ม boot_count แล้วบันทึก
void mb_settings_load(rm_settings_t *s, uint16_t *boot_count);

// เปิด UART ตามค่าตั้ง แล้วเริ่ม task ตอบ Modbus (คอร์ MB_CORE) · เรียกหลัง rm_init()
esp_err_t mb_slave_start(const rm_settings_t *s);

// lock ตัวเดียวกับที่ task Modbus ใช้ตอนตอบ — ฝั่งคำนวณต้องถือไว้ตอนเรียก rm_*()
void mb_lock(void);
void mb_unlock(void);

// จำนวนเฟรมเสีย (CRC ผิด · ยาวผิด · บัฟเฟอร์ล้น) ตั้งแต่บูต
uint32_t mb_rx_err(void);
