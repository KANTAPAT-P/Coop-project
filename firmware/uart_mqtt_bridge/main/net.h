#pragma once
#include <stdbool.h>
#include <stdint.h>

void net_start(void);                       // WiFi + SNTP + MQTT (ThingsBoard) · บล็อกรอ WiFi ≤ 30 s + NTP ≤ 10 s
bool net_ready(void);                       // ต่อ MQTT อยู่ (เรียกก่อน net_start ได้ = false)
bool net_publish_telemetry(const char *json);   // false = ยังไม่ต่อ MQTT / ส่งไม่เข้าคิว · topic ของ device ตัวเอง
bool net_publish(const char *topic, const char *json);   // เหมือนข้างบนแต่เลือก topic เอง (เช่น v1/gateway/telemetry)
int64_t net_time_ms(void);                  // เวลาจริง UTC (ms) · 0 = ยังไม่ sync NTP
int net_rssi(void);                         // dBm · 0 = ยังไม่ต่อ WiFi
uint32_t net_sent(void);
uint32_t net_acked(void);                   // broker ตอบรับ (PUBACK) แล้ว
