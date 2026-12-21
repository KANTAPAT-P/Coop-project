#pragma once
#include <stddef.h>
#include <stdint.h>

// ตัวรับ ESP-NOW จากบอร์ดเขียว (W1 · docs/poc-integration-plan.md)
// เรียกหลัง net_start() — ESP-NOW ใช้วิทยุของ WiFi และฟังอยู่บนช่องที่ STA ต่อ hotspot อยู่
// sink = ฟังก์ชันที่รับข้อความที่ผ่านการตรวจแล้ว (เรียกจาก task ของ espnow_rx ไม่ใช่จาก callback ของ WiFi)
//        NULL = แค่พิมพ์ log (W1)
typedef void (*espnow_sink_t)(const char *json, size_t len);
void espnow_rx_start(espnow_sink_t sink);

uint32_t espnow_rx_count(void);     // ผ่านด่าน MAC + JSON แล้ว
uint32_t espnow_rx_bad(void);       // MAC ถูกแต่เนื้อหาไม่ใช่ JSON object หนึ่งก้อน
uint32_t espnow_rx_drop(void);      // คิวเต็ม (task ตามไม่ทัน) · ควรเป็น 0
uint32_t espnow_rx_other(void);     // มาจาก MAC อื่น (อุปกรณ์ ESP-NOW ของคนอื่นแถวนั้น) · ไม่ใช่ error
