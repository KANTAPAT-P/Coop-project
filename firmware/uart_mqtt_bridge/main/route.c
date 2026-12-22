#include "route.h"
#include <string.h>

typedef struct {
    const char *k;   // ชี้ที่ '"' ตัวเปิดของคีย์
    size_t kl;       // รวมเครื่องหมายคำพูดทั้งสองข้าง
    const char *v;
    size_t vl;
} member_t;

static size_t skip_ws(const char *s, size_t i, size_t n)
{
    while (i < n && (s[i] == ' ' || s[i] == '\t')) i++;
    return i;
}

// s[i] == '"' → คืนตำแหน่งถัดจาก '"' ตัวปิด · n + 1 = ไม่ครบ
static size_t skip_string(const char *s, size_t i, size_t n)
{
    for (i++; i < n; i++) {
        if (s[i] == '\\') { i++; continue; }
        if (s[i] == '"') return i + 1;
    }
    return n + 1;
}

// เดินค่าหนึ่งค่าไปจนเจอ ',' หรือ '}' ที่ชั้นเดียวกัน → คืนตำแหน่งตัวคั่นนั้น · n + 1 = ผิดรูป
static size_t skip_value(const char *s, size_t i, size_t n)
{
    int depth = 0;
    while (i < n) {
        char c = s[i];
        if (c == '"') {
            i = skip_string(s, i, n);
            if (i > n) return n + 1;
            continue;
        }
        if (c == '{' || c == '[') depth++;
        else if (c == '}' || c == ']') {
            if (depth == 0) return i;
            depth--;
        } else if (c == ',' && depth == 0) {
            return i;
        }
        i++;
    }
    return n + 1;
}

// object s[a..b) โดย s[a] == '{' และ s[b-1] == '}' → แตกเป็นรายการคีย์/ค่า · คืนจำนวน · -1 ผิดรูป · -2 เกิน max
static int members(const char *s, size_t a, size_t b, member_t *m, int max)
{
    if (b - a < 2 || s[a] != '{' || s[b - 1] != '}') return -1;
    size_t end = b - 1;              // ตำแหน่ง '}'
    size_t i = skip_ws(s, a + 1, end);
    int cnt = 0;
    if (i == end) return 0;
    while (1) {
        if (i >= end || s[i] != '"') return -1;
        size_t k0 = i;
        i = skip_string(s, i, end);
        if (i > end) return -1;
        size_t kl = i - k0;
        i = skip_ws(s, i, end);
        if (i >= end || s[i] != ':') return -1;
        i = skip_ws(s, i + 1, end);
        size_t v0 = i;
        size_t d = skip_value(s, i, end + 1);   // +1 ให้เห็น '}' ตัวปิดเป็นตัวคั่น
        if (d > end) return -1;
        size_t v1 = d;
        while (v1 > v0 && (s[v1 - 1] == ' ' || s[v1 - 1] == '\t')) v1--;
        if (v1 == v0) return -1;
        if (cnt >= max) return -2;
        m[cnt].k = s + k0; m[cnt].kl = kl; m[cnt].v = s + v0; m[cnt].vl = v1 - v0;
        cnt++;
        if (d == end) return cnt;
        i = skip_ws(s, d + 1, end);          // ข้าม ','
    }
}

static bool key_is(const member_t *m, const char *name)
{
    size_t l = strlen(name);
    return m->kl == l + 2 && memcmp(m->k + 1, name, l) == 0;
}

static bool key_has_prefix(const member_t *m, const char *p)
{
    size_t l = strlen(p);
    return m->kl >= l + 2 && memcmp(m->k + 1, p, l) == 0;
}

// เติม "key":value ต่อท้าย buf (เปิด '{' ให้ตอนตัวแรก) · false = ไม่พอ
static bool append(char *buf, size_t cap, size_t *len, const member_t *m)
{
    size_t need = 1 + m->kl + 1 + m->vl + 1;   // '{' หรือ ',' · คีย์ · ':' · ค่า · เผื่อ '}'
    if (*len + need + 1 > cap) return false;   // +1 สำหรับ '\0'
    char sep = (*len == 0) ? '{' : ',';     // แยกบรรทัด: อ่าน *len ก่อนเพิ่ม (ถ้ารวมเป็นนิพจน์เดียว = undefined behavior)
    buf[(*len)++] = sep;
    memcpy(buf + *len, m->k, m->kl); *len += m->kl;
    buf[(*len)++] = ':';
    memcpy(buf + *len, m->v, m->vl); *len += m->vl;
    return true;
}

static bool parse_ts(const member_t *m, int64_t *ts)
{
    if (m->vl == 0 || m->vl > 18) return false;
    int64_t t = 0;
    for (size_t i = 0; i < m->vl; i++) {
        char c = m->v[i];
        if (c < '0' || c > '9') return false;
        t = t * 10 + (c - '0');
    }
    if (t <= 0) return false;
    *ts = t;
    return true;
}

route_result_t route_split(const char *s, size_t n, const char *own_prefix,
                           char *child, size_t child_cap, size_t *child_len,
                           char *own, size_t own_cap, size_t *own_len,
                           int64_t *ts)
{
    member_t top[ROUTE_MAX_KEYS], vals[ROUTE_MAX_KEYS];
    *child_len = 0; *own_len = 0; *ts = 0;
    if (child_cap) child[0] = '\0';
    if (own_cap) own[0] = '\0';

    size_t a = skip_ws(s, 0, n), b = n;
    while (b > a && (s[b - 1] == ' ' || s[b - 1] == '\t')) b--;

    int nt = members(s, a, b, top, ROUTE_MAX_KEYS);
    if (nt == -2) return ROUTE_TOO_MANY;
    if (nt < 0) return ROUTE_SHAPE;

    const member_t *values = NULL;
    for (int i = 0; i < nt; i++) if (key_is(&top[i], "values")) values = &top[i];

    int nv;
    const member_t *list;
    if (values) {
        // รูปห่อ: ยอมแค่ ts กับ values
        for (int i = 0; i < nt; i++) {
            if (&top[i] == values) continue;
            if (!key_is(&top[i], "ts") || !parse_ts(&top[i], ts)) return ROUTE_SHAPE;
        }
        size_t va = (size_t)(values->v - s);
        nv = members(s, va, va + values->vl, vals, ROUTE_MAX_KEYS);
        if (nv == -2) return ROUTE_TOO_MANY;
        if (nv < 0) return ROUTE_SHAPE;
        list = vals;
    } else {
        for (int i = 0; i < nt; i++) if (key_is(&top[i], "ts")) return ROUTE_SHAPE;
        nv = nt;
        list = top;
    }
    if (nv == 0) return ROUTE_EMPTY;

    for (int i = 0; i < nv; i++) {
        bool to_own = own_prefix && *own_prefix && key_has_prefix(&list[i], own_prefix);
        bool ok = to_own ? append(own, own_cap, own_len, &list[i])
                         : append(child, child_cap, child_len, &list[i]);
        if (!ok) return ROUTE_NO_ROOM;
    }
    if (*child_len) { child[(*child_len)++] = '}'; child[*child_len] = '\0'; }
    if (*own_len)   { own[(*own_len)++] = '}';     own[*own_len] = '\0'; }
    return ROUTE_OK;
}

const char *route_result_str(route_result_t r)
{
    switch (r) {
    case ROUTE_OK:       return "ok";
    case ROUTE_SHAPE:    return "shape";
    case ROUTE_EMPTY:    return "empty";
    case ROUTE_TOO_MANY: return "too_many_keys";
    case ROUTE_NO_ROOM:  return "no_room";
    }
    return "?";
}
