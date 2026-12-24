#include "line_check.h"
#include <string.h>

// ตรวจแบบเบาๆ ว่าบรรทัดเป็น JSON object หนึ่งก้อนที่ปิดครบ (ไม่ได้ parse ค่าจริง)
// - ขึ้นต้น '{' ลงท้าย '}' · วงเล็บ {} [] สมดุล · ไม่มีอักขระควบคุม · ไม่มีอะไรต่อท้ายหลังปิด
// - *has_ts = true ถ้าชั้นนอกสุดมีคีย์ "ts" (ผู้ส่งใส่เวลามาเอง)
// ⚠️ ไม่ได้ตรวจว่าตัวเลข/คอมมาถูกไวยากรณ์ — ThingsBoard ยังอาจปฏิเสธบรรทัดที่ผ่านตรงนี้
line_result_t line_check(const char *s, size_t n, bool *has_ts)
{
    *has_ts = false;
    size_t a = 0, b = n;
    // ตัดช่องว่างหัวท้าย: a = ตัวแรก · b = หลังตัวสุดท้าย
    while (a < b && (s[a] == ' ' || s[a] == '\t')) a++;
    while (b > a && (s[b - 1] == ' ' || s[b - 1] == '\t')) b--;
    // ต้องเป็น {...} อย่างน้อย "{}"
    if (b - a < 2 || s[a] != '{' || s[b - 1] != '}') return LINE_NOT_OBJECT;

    int depth = 0;
    bool in_str = false, esc = false;
    size_t str_start = 0;
    // วนทีละตัวอักษร: นับความลึกของวงเล็บ โดยข้ามสิ่งที่อยู่ในสตริง "..." (รวม \" ที่ escape)
    for (size_t i = a; i < b; i++) {
        unsigned char c = (unsigned char)s[i];
        if (c < 0x20) return LINE_CTRL_CHAR;       // อักขระควบคุม (เช่นไบต์ขยะจากสาย) → ไม่ใช่ข้อความ
        if (in_str) {                              // อยู่ในสตริง: สนใจแค่ \ กับ " ที่ปิดสตริง

            if (esc) { esc = false; continue; }
            if (c == '\\') { esc = true; continue; }
            if (c == '"') {                        // ปิดสตริง
                in_str = false;
                // คีย์ชั้นบนสุดชื่อ "ts" = สตริง "ts" ที่ depth 1 ตามด้วย ':'
                if (depth == 1 && i - str_start == 3 && memcmp(s + str_start, "\"ts", 3) == 0) {
                    size_t j = i + 1;
                    while (j < b && (s[j] == ' ' || s[j] == '\t')) j++;
                    if (j < b && s[j] == ':') *has_ts = true;
                }
            }
            continue;
        }
        if (c == '"') { in_str = true; str_start = i; continue; }   // เปิดสตริง (จำตำแหน่งไว้ดูว่าเป็นคีย์ "ts" ไหม)
        if (c == '{' || c == '[') depth++;
        else if (c == '}' || c == ']') {
            if (--depth < 0) return LINE_UNBALANCED;
            if (depth == 0 && i != b - 1) return LINE_UNBALANCED;   // มีของต่อท้ายหลังปิด object
        }
    }
    if (in_str || depth != 0) return LINE_UNBALANCED;   // สตริงไม่ปิด หรือวงเล็บไม่ครบ
    return LINE_OK;
}

// แปลงผลเป็นข้อความสั้นสำหรับ "ERR json:<...>" และ log
const char *line_result_str(line_result_t r)
{
    switch (r) {
    case LINE_OK:         return "ok";
    case LINE_NOT_OBJECT: return "not_object";
    case LINE_UNBALANCED: return "unbalanced";
    case LINE_CTRL_CHAR:  return "ctrl_char";
    }
    return "?";
}
