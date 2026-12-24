#pragma once
// ภาพ register ของ vib_node ตาม docs/modbus-register-map.md (map_version 1) — C ล้วน ทดสอบบนโน้ตบุ๊กได้
//
// 🚨 ที่อยู่ในไฟล์นี้ต้องตรงกับเอกสาร · แก้ที่นี่ต้องแก้เอกสารก่อนแล้วขึ้น map_version
//    (⬜ ยังไม่มีแหล่งความจริงที่เครื่องอ่านได้ — ดูหัวข้อ 7 ของเอกสาร)
//
// การล็อก: ทุกฟังก์ชันในไฟล์นี้ไม่ล็อกเอง · ผู้เรียก (mb_slave.c · app_main.c) ต้องถือ lock ตัวเดียวกัน
// → คำขอหนึ่งครั้งเห็นชุดค่าเก่าทั้งหมดหรือใหม่ทั้งหมด (กติกาข้อ 5.1)
#include <stdbool.h>
#include <stdint.h>

#define RM_MAP_VERSION      1
#define RM_FEATURE_DEF      1
#define RM_MAGIC            0x4650
#define RM_INPUT_N          96      // input register 0–95
#define RM_HOLD_N           22      // holding register 0–21
#define RM_AXES             3
#define RM_FEATS            8       // p2p rms kurt crest h1_frac r21 e_low e_mid (ลำดับเดียวกับ lowband.FEATURES)

// ที่อยู่ input register (FC04)
enum {
    IR_MAGIC = 0, IR_MAP_VERSION = 1, IR_FW_VERSION = 2, IR_FEATURE_DEF = 3, IR_WINDOW_N = 4,
    IR_ODR = 5, IR_RANGE = 6, IR_TEST_FLOAT = 7,
    IR_WC_HEAD = 10, IR_WIN_END_MS = 12, IR_STATUS = 14, IR_SAMPLES = 15, IR_FS = 16, IR_ROT_USED = 18,
    IR_MEAN_X = 20, IR_CLIP = 26, IR_FEAT = 28, IR_WC_TAIL = 76,
    IR_OVR_TOTAL = 80, IR_RX_ERR = 82, IR_UPTIME = 84, IR_COMPUTE_LAST = 86, IR_COMPUTE_MAX = 88,
    IR_BOOT_COUNT = 90, IR_RESET_REASON = 91, IR_ROT_AGE = 92, IR_FREE_HEAP = 94,
};

// ที่อยู่ holding register (FC03 / FC16)
enum { HR_ROT_HINT = 0, HR_TOL = 2, HR_SLAVE_ID = 10, HR_BAUD = 11, HR_PARITY = 12, HR_UNLOCK = 20, HR_COMMAND = 21 };

// บิตใน status (ที่อยู่ 14)
#define ST_SENSOR_OK        (1u << 0)
#define ST_FIFO_OVERRUN     (1u << 1)
#define ST_SHORT_WINDOW     (1u << 2)
#define ST_ROT_MISSING      (1u << 3)
#define ST_CLIPPED          (1u << 4)
#define ST_WARMUP           (1u << 5)
#define ST_RAW_STREAMING    (1u << 6)
#define ST_TOL_CLAMPED      (1u << 7)

#define RM_UNLOCK_KEY       0xA55A
#define RM_UNLOCK_MS        10000   // unlock มีอายุ 10 s
#define RM_ROT_STALE_MS     30000   // rot_hint_hz เก่ากว่านี้ = ROT_MISSING
#define RM_ROT_MAX_HZ       200.0f  // ค่าที่ยอมรับได้ของ rot_hint_hz (0 = ไม่รู้)
#define RM_TOL_MAX_HZ       20.0f

// ผลของหนึ่งหน้าต่าง → บล็อกการวัด 10–77
typedef struct {
    uint32_t counter;               // window_counter (ใส่ทั้งหัวและท้าย)
    uint32_t end_ms;
    uint16_t status;
    uint16_t samples;
    float    fs;
    float    rot_used;              // NaN = ไม่มีความเร็วรอบ
    float    mean[RM_AXES];
    uint16_t clip;
    float    feat[RM_AXES][RM_FEATS];   // NaN = ยังไม่ได้คำนวณ / คำนวณไม่ได้
} rm_window_t;

// ค่าตั้งเครื่อง (มีผลหลังบันทึก + รีบูต)
typedef struct {
    uint8_t slave_id;               // 1–247
    uint8_t baud_code;              // 0 = 9,600 · 1 = 19,200 · 2 = 38,400 · 3 = 115,200
    uint8_t parity;                 // 0 = none · 1 = even
} rm_settings_t;

// งานที่ต้องทำหลังส่งคำตอบไปแล้ว (รีบูตก่อนตอบ = master ได้ timeout)
typedef enum { RM_ACT_NONE = 0, RM_ACT_SAVE_REBOOT, RM_ACT_REBOOT } rm_action_t;

void rm_init(const rm_settings_t *s, uint16_t fw_version, uint16_t window_n, uint16_t odr_hz, uint16_t range_g);
void rm_set_window(const rm_window_t *w);
// ตัวนับดิบตั้งแต่บูต · regmap หักค่าฐานเองเมื่อ master สั่งล้าง (command 3)
void rm_set_diag(uint32_t fifo_ovr_total, uint32_t rx_err_total, uint32_t compute_us_last,
                 uint16_t boot_count, uint16_t reset_reason, uint16_t free_heap_kb);

uint8_t rm_read_input(uint16_t addr, uint16_t n, uint16_t *out, uint64_t now_ms);
uint8_t rm_read_holding(uint16_t addr, uint16_t n, uint16_t *out);
uint8_t rm_write_holding(uint16_t addr, uint16_t n, const uint16_t *val, uint64_t now_ms);

// ความเร็วรอบที่ master ให้มา · *missing = true ถ้าไม่เคยได้ / เก่าเกิน 30 s / เป็น 0
float rm_rot_hint(uint64_t now_ms, bool *missing);
// tol_hz ที่ใช้จริง (ไม่ต่ำกว่าหนึ่งช่องความถี่ bin_hz) · *clamped = true ถ้าต้องขยาย
float rm_tol_hz(float bin_hz, bool *clamped);
// หยิบงานที่ค้าง (แล้วล้าง) · *s = ค่าตั้งที่ master เขียนไว้ (ใช้ตอนบันทึก)
rm_action_t rm_take_action(rm_settings_t *s);
