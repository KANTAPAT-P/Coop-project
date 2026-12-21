#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

// ESP-NOW ไปหา ESP32 bridge (W1 · docs/poc-integration-plan.md)
// เรียกหลัง net_start() เท่านั้น — ESP-NOW ใช้วิทยุของ WiFi และต้องอยู่ช่องเดียวกับ bridge
// (ทั้งสองบอร์ดต่อ hotspot ตัวเดียวกัน = ช่องตรงกันเอง)
void espnow_link_start(void);
bool espnow_link_send(const char *data, size_t len);   // false = ยาวเกิน / ส่งเข้าคิวไม่ได้
uint32_t espnow_link_sent(void);    // เรียก esp_now_send() สำเร็จ
uint32_t espnow_link_ok(void);      // ได้ ACK ระดับ MAC จาก bridge (unicast เท่านั้น · broadcast นับ ok เสมอ)
uint32_t espnow_link_fail(void);    // ไม่ได้ ACK = bridge ไม่ได้ยิน (ปิดอยู่ · คนละช่อง · MAC ผิด)
