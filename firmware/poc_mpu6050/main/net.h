#pragma once
#include <stdbool.h>
#include <stdint.h>

void net_start(void);                       // WiFi + SNTP + MQTT (ThingsBoard)
bool net_publish_telemetry(const char *json);   // false = ยังไม่ต่อ MQTT / ส่งไม่เข้าคิว
int64_t net_time_ms(void);                  // เวลาจริง UTC (ms) · 0 = ยังไม่ sync NTP
uint32_t net_sent(void);
uint32_t net_acked(void);                   // broker ตอบรับ (PUBACK) แล้ว
