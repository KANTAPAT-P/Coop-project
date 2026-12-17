#include "line_check.h"
#include <string.h>

line_result_t line_check(const char *s, size_t n, bool *has_ts)
{
    *has_ts = false;
    size_t a = 0, b = n;
    while (a < b && (s[a] == ' ' || s[a] == '\t')) a++;
    while (b > a && (s[b - 1] == ' ' || s[b - 1] == '\t')) b--;
    if (b - a < 2 || s[a] != '{' || s[b - 1] != '}') return LINE_NOT_OBJECT;

    int depth = 0;
    bool in_str = false, esc = false;
    size_t str_start = 0;
    for (size_t i = a; i < b; i++) {
        unsigned char c = (unsigned char)s[i];
        if (c < 0x20) return LINE_CTRL_CHAR;
        if (in_str) {
            if (esc) { esc = false; continue; }
            if (c == '\\') { esc = true; continue; }
            if (c == '"') {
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
        if (c == '"') { in_str = true; str_start = i; continue; }
        if (c == '{' || c == '[') depth++;
        else if (c == '}' || c == ']') {
            if (--depth < 0) return LINE_UNBALANCED;
            if (depth == 0 && i != b - 1) return LINE_UNBALANCED;   // มีของต่อท้ายหลังปิด object
        }
    }
    if (in_str || depth != 0) return LINE_UNBALANCED;
    return LINE_OK;
}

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
