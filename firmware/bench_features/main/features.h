// ตัวชี้วัด 8 ตัวต่อแกน ตามนิยามใน src/features/lowband.py + สเปกตรัมย่อ 32 ย่าน (ทาง A)
// ต้นฉบับคือ lowband.py — ถ้าแก้นิยามที่นี่ ต้องแก้ที่นั่นด้วย (บทเรียน feature C ≠ Python ใน CLAUDE.md)
#pragma once
#include <stdint.h>
#include "esp_err.h"

#define FEAT_N      4096    // จุดต่อหน้าต่าง = 1.28 s ที่ 3,200 Hz
#define FEAT_NBANDS 32      // สเปกตรัมย่อ (⬜ การแบ่งย่านยังไม่ได้เลือก ตอนนี้เป็น log 5 Hz ถึง top)

typedef struct {
    float p2p, rms, kurt, crest, h1_frac, r21, e_low, e_mid;
} feat_t;

// เวลาของแต่ละขั้น หน่วยไมโครวินาที (ของแกนเดียว)
typedef struct {
    uint32_t demean;   // int16 → g · ลบค่าเฉลี่ย · p2p
    uint32_t hp;       // high-pass 10 Hz (Butterworth อันดับ 4) ไป-กลับ
    uint32_t moments;  // rms · kurt · crest
    uint32_t fft;      // Hann + FFT 4,096 จุด + กำลังต่อช่อง
    uint32_t spec;     // h1_frac · r21 · e_low · e_mid · 32 ย่าน
} feat_timing_t;

esp_err_t feat_init(float fs);
size_t feat_ram_bytes(void);

// raw = ข้อมูล int16 สลับแกนแบบที่ FIFO ของ ADXL345 ส่งออกมา (x y z x y z ...) · stride = 3 · เริ่มที่แกนที่ต้องการ
void feat_compute(const int16_t *raw, int stride, float lsb_g, float rot_hz, float tol_hz,
                  feat_t *out, uint8_t bands[FEAT_NBANDS], feat_timing_t *t);
