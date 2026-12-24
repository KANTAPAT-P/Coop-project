// ภาพ register ของ vib_node — ดูข้อตกลงใน regmap.h และ docs/modbus-register-map.md
#include "regmap.h"

#include <math.h>
#include <string.h>
#include "modbus_rtu.h"     // รหัส exception

static uint16_t s_in[RM_INPUT_N];       // input register ทั้งหมด (ที่อยู่สำรอง = 0)
static uint16_t s_hold[RM_HOLD_N];      // holding register (unlock / command อ่านได้ 0 เสมอ)
static bool     s_rot_seen;             // master เคยเขียน rot_hint_hz แล้วหรือยัง
static uint64_t s_rot_t_ms;             // เวลาที่เขียน rot_hint_hz ครั้งล่าสุด
static bool     s_unlocked;
static uint64_t s_unlock_t_ms;
static rm_action_t s_action;
// ตัวนับวินิจฉัย: ค่าดิบจาก app · ค่าฐาน (ตอนสั่งล้าง) · ที่รายงาน = ดิบ − ฐาน
static uint32_t s_ovr_raw, s_ovr_base, s_rx_raw, s_rx_base, s_cmax;

// ---------------------------------------------------------------- แปลงค่า 32 บิต ↔ สอง register (ABCD = word สูงก่อน)
static void put_u32(uint16_t *r, uint32_t v)
{
    r[0] = (uint16_t)(v >> 16);
    r[1] = (uint16_t)(v & 0xFFFF);
}

static uint32_t get_u32(const uint16_t *r)
{
    return ((uint32_t)r[0] << 16) | r[1];
}

// float → สอง register · NaN ทุกแบบถูกแทนด้วย NaN มาตรฐาน 0x7FC00000 (ตามข้อตกลง "ห้ามใช้ 0 แทน")
static void put_f32(uint16_t *r, float f)
{
    uint32_t u;
    if (isnan(f)) u = 0x7FC00000u;
    else memcpy(&u, &f, sizeof u);
    put_u32(r, u);
}

static float get_f32(const uint16_t *r)
{
    uint32_t u = get_u32(r);
    float f;
    memcpy(&f, &u, sizeof f);
    return f;
}

// ---------------------------------------------------------------- ตั้งค่า
// ล้างทุกอย่าง → ใส่บล็อกระบุตัวตน (คงที่ตลอดการทำงาน) → ค่าเริ่มต้นของ holding
void rm_init(const rm_settings_t *s, uint16_t fw_version, uint16_t window_n, uint16_t odr_hz, uint16_t range_g)
{
    memset(s_in, 0, sizeof s_in);
    memset(s_hold, 0, sizeof s_hold);
    s_in[IR_MAGIC] = RM_MAGIC;
    s_in[IR_MAP_VERSION] = RM_MAP_VERSION;
    s_in[IR_FW_VERSION] = fw_version;
    s_in[IR_FEATURE_DEF] = RM_FEATURE_DEF;
    s_in[IR_WINDOW_N] = window_n;
    s_in[IR_ODR] = odr_hz;
    s_in[IR_RANGE] = range_g;
    put_f32(&s_in[IR_TEST_FLOAT], 123.456f);    // master ใช้ตรวจลำดับไบต์
    // ยังไม่มีหน้าต่างแรก: ตัวนับ 0 · ค่าวัดทั้งหมด NaN
    rm_window_t w;
    memset(&w, 0, sizeof w);
    w.fs = w.rot_used = NAN;
    for (int a = 0; a < RM_AXES; a++) {
        w.mean[a] = NAN;
        for (int k = 0; k < RM_FEATS; k++) w.feat[a][k] = NAN;
    }
    rm_set_window(&w);
    put_f32(&s_hold[HR_ROT_HINT], 0.0f);        // 0 = ไม่รู้ความเร็วรอบ
    put_f32(&s_hold[HR_TOL], 1.0f);
    s_hold[HR_SLAVE_ID] = s->slave_id;
    s_hold[HR_BAUD] = s->baud_code;
    s_hold[HR_PARITY] = s->parity;
    s_rot_seen = s_unlocked = false;
    s_action = RM_ACT_NONE;
    s_ovr_raw = s_ovr_base = s_rx_raw = s_rx_base = s_cmax = 0;
}

// เขียนผลหนึ่งหน้าต่างลงบล็อก 10–77 ทั้งบล็อก · ตัวนับหัวและท้ายเป็นค่าเดียวกัน
void rm_set_window(const rm_window_t *w)
{
    put_u32(&s_in[IR_WC_HEAD], w->counter);
    put_u32(&s_in[IR_WIN_END_MS], w->end_ms);
    s_in[IR_STATUS] = w->status;
    s_in[IR_SAMPLES] = w->samples;
    put_f32(&s_in[IR_FS], w->fs);
    put_f32(&s_in[IR_ROT_USED], w->rot_used);
    for (int a = 0; a < RM_AXES; a++) put_f32(&s_in[IR_MEAN_X + 2 * a], w->mean[a]);
    s_in[IR_CLIP] = w->clip;
    // ตัวชี้วัด: ที่อยู่ = 28 + แกน × 16 + ลำดับ × 2
    for (int a = 0; a < RM_AXES; a++)
        for (int k = 0; k < RM_FEATS; k++)
            put_f32(&s_in[IR_FEAT + a * 16 + k * 2], w->feat[a][k]);
    put_u32(&s_in[IR_WC_TAIL], w->counter);
}

void rm_set_diag(uint32_t fifo_ovr_total, uint32_t rx_err_total, uint32_t compute_us_last,
                 uint16_t boot_count, uint16_t reset_reason, uint16_t free_heap_kb)
{
    s_ovr_raw = fifo_ovr_total;
    s_rx_raw = rx_err_total;
    if (compute_us_last > s_cmax) s_cmax = compute_us_last;     // regmap จำค่าสูงสุดเอง (ล้างได้ด้วย command 3)
    put_u32(&s_in[IR_COMPUTE_LAST], compute_us_last);
    s_in[IR_BOOT_COUNT] = boot_count;
    s_in[IR_RESET_REASON] = reset_reason;
    s_in[IR_FREE_HEAP] = free_heap_kb;
}

// ---------------------------------------------------------------- อ่าน
// อ่าน input register · ค่าที่ขึ้นกับเวลา (uptime · อายุ rot_hint) และตัวนับที่หักฐาน คำนวณ ณ ตอนอ่าน
uint8_t rm_read_input(uint16_t addr, uint16_t n, uint16_t *out, uint64_t now_ms)
{
    if ((uint32_t)addr + n > RM_INPUT_N) return MB_EX_ADDRESS;  // ข้ามขอบตาราง
    put_u32(&s_in[IR_OVR_TOTAL], s_ovr_raw - s_ovr_base);
    put_u32(&s_in[IR_RX_ERR], s_rx_raw - s_rx_base);
    put_u32(&s_in[IR_UPTIME], (uint32_t)(now_ms / 1000));
    put_u32(&s_in[IR_COMPUTE_MAX], s_cmax);
    // อายุของ rot_hint · ไม่เคยได้รับ = 0xFFFFFFFF
    uint64_t age = s_rot_seen ? now_ms - s_rot_t_ms : 0xFFFFFFFFu;
    put_u32(&s_in[IR_ROT_AGE], age > 0xFFFFFFFFu ? 0xFFFFFFFFu : (uint32_t)age);
    memcpy(out, &s_in[addr], n * sizeof(uint16_t));
    return MB_EX_NONE;
}

uint8_t rm_read_holding(uint16_t addr, uint16_t n, uint16_t *out)
{
    if ((uint32_t)addr + n > RM_HOLD_N) return MB_EX_ADDRESS;
    memcpy(out, &s_hold[addr], n * sizeof(uint16_t));
    return MB_EX_NONE;      // unlock / command เก็บเป็น 0 เสมอ จึงอ่านได้ 0
}

// ---------------------------------------------------------------- เขียน
static bool is_reserved_hold(uint16_t a)
{
    return (a >= 4 && a <= 9) || (a >= 13 && a <= 19);
}

// เขียน holding แบบ "ทั้งคำขอหรือไม่เลย": ตรวจทุกข้อกับสำเนาก่อน ผ่านหมดแล้วค่อยใช้จริง
// ขั้นตอน: ขอบตาราง → ที่อยู่สำรอง → float ต้องเขียนครบคู่ → ตรวจค่า → ตรวจ unlock/command → ใช้จริง
uint8_t rm_write_holding(uint16_t addr, uint16_t n, const uint16_t *val, uint64_t now_ms)
{
    if ((uint32_t)addr + n > RM_HOLD_N) return MB_EX_ADDRESS;
    uint16_t end = (uint16_t)(addr + n);                    // หลังตัวสุดท้าย
    // ห้ามเขียนช่องสำรอง
    for (uint16_t a = addr; a < end; a++)
        if (is_reserved_hold(a)) return MB_EX_ADDRESS;
    // float (0–1 · 2–3) ต้องเขียนครบทั้งสอง word ในคำขอเดียว (กัน torn write)
    for (uint16_t p = 0; p <= 2; p += 2) {
        bool hi = addr <= p && p < end, lo = addr <= p + 1 && p + 1 < end;
        if (hi != lo) return MB_EX_VALUE;
    }

    uint16_t tmp[RM_HOLD_N];
    memcpy(tmp, s_hold, sizeof tmp);
    memcpy(&tmp[addr], val, n * sizeof(uint16_t));
    bool w_rot = addr <= HR_ROT_HINT && HR_ROT_HINT < end;
    bool w_tol = addr <= HR_TOL && HR_TOL < end;
    bool w_unlock = addr <= HR_UNLOCK && HR_UNLOCK < end;
    bool w_cmd = addr <= HR_COMMAND && HR_COMMAND < end;

    // ตรวจค่า: ความเร็วรอบ 0–200 Hz (0 = ไม่รู้) · tol > 0 · ค่าตั้งเครื่องอยู่ในช่วง
    float rot = get_f32(&tmp[HR_ROT_HINT]), tol = get_f32(&tmp[HR_TOL]);
    if (w_rot && !(isfinite(rot) && rot >= 0.0f && rot <= RM_ROT_MAX_HZ)) return MB_EX_VALUE;
    if (w_tol && !(isfinite(tol) && tol > 0.0f && tol <= RM_TOL_MAX_HZ)) return MB_EX_VALUE;
    if (tmp[HR_SLAVE_ID] < 1 || tmp[HR_SLAVE_ID] > 247) return MB_EX_VALUE;
    if (tmp[HR_BAUD] > 3 || tmp[HR_PARITY] > 1) return MB_EX_VALUE;

    // unlock ในคำขอนี้ (เขียน 0xA55A) หรือยังไม่หมดอายุจากคำขอก่อน
    bool unlock_now = w_unlock && tmp[HR_UNLOCK] == RM_UNLOCK_KEY;
    bool unlocked = unlock_now || (s_unlocked && now_ms - s_unlock_t_ms <= RM_UNLOCK_MS);
    rm_action_t act = RM_ACT_NONE;
    if (w_cmd) {
        uint16_t c = tmp[HR_COMMAND];
        if (c == 1) {                       // บันทึก + รีบูต: ต้อง unlock ก่อน
            if (!unlocked) return MB_EX_VALUE;
            act = RM_ACT_SAVE_REBOOT;
        } else if (c == 2) {
            act = RM_ACT_REBOOT;
        } else if (c > 3) {                 // 0 = ไม่ทำอะไร · 3 = ล้างตัวนับ (ทำข้างล่าง)
            return MB_EX_VALUE;
        }
    }

    // ---- ผ่านทุกข้อแล้ว → ใช้จริง
    if (w_unlock) {
        s_unlocked = unlock_now;            // เขียนค่าอื่นที่ไม่ใช่กุญแจ = ยกเลิก unlock
        s_unlock_t_ms = now_ms;
    }
    if (w_cmd && tmp[HR_COMMAND] == 3) {    // ล้างตัวนับวินิจฉัย: จำค่าดิบตอนนี้เป็นฐาน
        s_ovr_base = s_ovr_raw;
        s_rx_base = s_rx_raw;
        s_cmax = 0;
    }
    if (act == RM_ACT_SAVE_REBOOT) s_unlocked = false;      // กุญแจใช้ได้ครั้งเดียว
    if (act != RM_ACT_NONE) s_action = act;
    tmp[HR_UNLOCK] = tmp[HR_COMMAND] = 0;   // สองช่องนี้เป็นคำสั่ง ไม่เก็บค่า
    memcpy(s_hold, tmp, sizeof tmp);
    if (w_rot) {
        s_rot_seen = true;
        s_rot_t_ms = now_ms;
    }
    return MB_EX_NONE;
}

// ---------------------------------------------------------------- ให้ฝั่งคำนวณใช้
float rm_rot_hint(uint64_t now_ms, bool *missing)
{
    float rot = get_f32(&s_hold[HR_ROT_HINT]);
    // ไม่เคยได้รับ · เก่าเกิน 30 s (master ล่ม/หยุดเขียน) · 0 = master บอกว่าไม่รู้
    *missing = !s_rot_seen || now_ms - s_rot_t_ms > RM_ROT_STALE_MS || rot <= 0.0f;
    return *missing ? NAN : rot;
}

float rm_tol_hz(float bin_hz, bool *clamped)
{
    float tol = get_f32(&s_hold[HR_TOL]);
    *clamped = tol < bin_hz;                // แคบกว่าหนึ่งช่อง → หาพีคไม่เจอเงียบๆ (บทเรียน tol_hz)
    return *clamped ? bin_hz : tol;
}

rm_action_t rm_take_action(rm_settings_t *s)
{
    rm_action_t a = s_action;
    s_action = RM_ACT_NONE;
    s->slave_id = (uint8_t)s_hold[HR_SLAVE_ID];
    s->baud_code = (uint8_t)s_hold[HR_BAUD];
    s->parity = (uint8_t)s_hold[HR_PARITY];
    return a;
}
