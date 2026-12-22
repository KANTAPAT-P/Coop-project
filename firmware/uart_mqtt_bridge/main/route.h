#pragma once
// แยกบรรทัด JSON จาก M1W เป็นสองส่วน — ของ device ลูก (fan01) กับของ gateway เอง (bridge-01)
// C ล้วน ไม่พึ่ง ESP-IDF → ทดสอบบนโน้ตบุ๊กได้: test_scripts/esp32_bridge/route_selftest.c
//
// รับได้สองรูป (รูปเดียวกับที่ line_check ผ่านแล้ว)
//   {"k":v,...}                     ไม่มีเวลา → *ts = 0
//   {"ts":<จำนวนเต็ม>,"values":{...}}   ห้ามมีคีย์ชั้นบนอื่น
// คีย์ใน values ที่ขึ้นต้นด้วย own_prefix → own · ที่เหลือ → child (ลำดับคีย์คงเดิม · ค่าถูกคัดลอกดิบ ไม่ parse)
// ผลลัพธ์เป็น object "{...}" · len = 0 = ไม่มีคีย์ฝั่งนั้น
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef enum {
    ROUTE_OK = 0,
    ROUTE_SHAPE,     // ไม่ใช่ object · values ไม่ใช่ object · มีคีย์ชั้นบนแปลก · ts ไม่ใช่จำนวนเต็มบวก · flat มีคีย์ ts
    ROUTE_EMPTY,     // ไม่มีคีย์ข้อมูลเลย
    ROUTE_TOO_MANY,  // คีย์เกิน ROUTE_MAX_KEYS
    ROUTE_NO_ROOM,   // บัฟเฟอร์ปลายทางไม่พอ
} route_result_t;

#define ROUTE_MAX_KEYS 48

route_result_t route_split(const char *s, size_t n, const char *own_prefix,
                           char *child, size_t child_cap, size_t *child_len,
                           char *own, size_t own_cap, size_t *own_len,
                           int64_t *ts);
const char *route_result_str(route_result_t r);
