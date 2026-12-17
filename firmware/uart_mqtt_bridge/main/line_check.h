#pragma once
#include <stdbool.h>
#include <stddef.h>

typedef enum {
    LINE_OK = 0,
    LINE_NOT_OBJECT,    // ไม่ขึ้นต้นด้วย '{' หรือไม่ลงท้ายด้วย '}'
    LINE_UNBALANCED,    // วงเล็บ/เครื่องหมายคำพูดไม่ครบคู่ (ข้อความขาดกลางทาง)
    LINE_CTRL_CHAR,     // มีอักขระควบคุมดิบ (ไบต์ขยะจาก baud ไม่ตรง / สายหลวม)
} line_result_t;

// ตรวจโครงสร้างแบบเบาๆ ว่าเป็น JSON object หนึ่งก้อน — ไม่ได้ parse เต็ม
// จุดประสงค์: กันขยะจากสาย (baud ผิด · ข้อความขาด) ไม่ให้ขึ้น ThingsBoard
// *has_ts = true ถ้ามีคีย์ "ts" ที่ชั้นบนสุด (ผู้ส่งใส่เวลาเองแล้ว)
line_result_t line_check(const char *s, size_t n, bool *has_ts);
const char *line_result_str(line_result_t r);
