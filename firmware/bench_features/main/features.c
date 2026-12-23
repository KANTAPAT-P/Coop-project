// ตัวชี้วัดย่านต่ำต่อแกน — แปลจาก src/features/lowband.py ทีละบรรทัด
//
// จุดที่ C ต่างจาก Python โดยรู้ตัว (⬜ ยังไม่ได้วัดว่าต่างกันเท่าไร — ต้องเทียบกับ raw ชุดเดียวกัน):
//   1. high-pass: Python ใช้ sosfiltfilt (มี padding + ค่าเริ่มต้นแบบ steady state)
//      ที่นี่กรองไป-กลับด้วยสถานะเริ่มเป็นศูนย์ → ต่างกันที่ขอบหน้าต่าง
//      เป็นกรณีที่หนักที่สุดด้านเวลา (สองรอบ) · ⬜ ตัวจริงอาจเลือก IIR ทางเดียวหรือแค่ลบค่าเฉลี่ย
//   2. บวกสะสมด้วย float32 (ESP32/S3 ไม่มี FPU สำหรับ double — double ช้ามาก)
//   3. FFT แบบเชิงซ้อนเต็ม 4,096 จุด (ใส่ส่วนจินตภาพเป็นศูนย์) — ช้ากว่าเทคนิค real FFT ราวเท่าตัว
//      ตั้งใจใช้แบบนี้เพราะเป็นขอบบนของเวลา และตรวจความถูกต้องง่าย
#include "features.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "esp_dsp.h"
#include "esp_heap_caps.h"
#include "esp_timer.h"

#define TOP_FRAC  0.8f      // นับพลังงานถึง 0.8 × Nyquist (lowband.TOP_FRAC)
#define P2P_SUB_S 0.06667f  // หน้าต่างย่อยของ p2p (lowband.P2P_SUB_MS)
#define HP_FC     10.0f     // high-pass 10 Hz (screen_signatures.highpass_sos)
#define BAND_DB_MIN (-120.0f)   // ⬜ ช่วง dB ของพิกเซล 8 บิต ยังไม่ได้เลือก — ตอนนี้ 0.47 dB ต่อขั้น
#define BAND_DB_MAX (0.0f)

static float s_fs, s_df, s_top, s_gain;
static float *s_x;      // สัญญาณหนึ่งแกน (g)
static float *s_c;      // บัฟเฟอร์ FFT เชิงซ้อน (re, im) × N
static float *s_win;    // Hann แบบ np.hanning (สมมาตร)
static float *s_pow;    // กำลังต่อช่อง 0..N/2
static int s_band_edge[FEAT_NBANDS + 1];
static float s_sos[2][5];   // b0 b1 b2 a1 a2 (a0 = 1)

static void *alloc16(size_t n)
{
    // FFT ของ esp-dsp บน S3 (คำสั่ง SIMD) ต้องการ 16-byte alignment · บังคับ SRAM ภายใน (PSRAM ช้ากว่า)
    return heap_caps_aligned_alloc(16, n, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
}

size_t feat_ram_bytes(void)
{
    return sizeof(float) * (FEAT_N + 2 * FEAT_N + FEAT_N + (FEAT_N / 2 + 1));
}

static void hp_design(float fs)
{
    // Butterworth อันดับ 4 = biquad สองตัว Q = 0.5412 และ 1.3066 (สูตร RBJ = bilinear ที่ prewarp ที่ fc)
    static const float q[2] = {0.54119610f, 1.30656296f};
    float w0 = 2.0f * (float)M_PI * HP_FC / fs;
    float cw = cosf(w0), sw = sinf(w0);
    for (int s = 0; s < 2; s++) {
        float alpha = sw / (2.0f * q[s]);
        float a0 = 1.0f + alpha;
        s_sos[s][0] = (1.0f + cw) / 2.0f / a0;
        s_sos[s][1] = -(1.0f + cw) / a0;
        s_sos[s][2] = (1.0f + cw) / 2.0f / a0;
        s_sos[s][3] = -2.0f * cw / a0;
        s_sos[s][4] = (1.0f - alpha) / a0;
    }
}

esp_err_t feat_init(float fs)
{
    s_fs = fs;
    s_df = fs / FEAT_N;
    s_top = TOP_FRAC * fs / 2.0f;
    s_x = alloc16(sizeof(float) * FEAT_N);
    s_c = alloc16(sizeof(float) * 2 * FEAT_N);
    s_win = alloc16(sizeof(float) * FEAT_N);
    s_pow = alloc16(sizeof(float) * (FEAT_N / 2 + 1));
    if (!s_x || !s_c || !s_win || !s_pow) return ESP_ERR_NO_MEM;

    esp_err_t err = dsps_fft2r_init_fc32(NULL, FEAT_N);
    if (err != ESP_OK) return err;

    double sum = 0;
    for (int i = 0; i < FEAT_N; i++) {
        s_win[i] = 0.5f - 0.5f * cosf(2.0f * (float)M_PI * i / (FEAT_N - 1));
        sum += s_win[i];
    }
    s_gain = (float)(sum / FEAT_N);   // ชดเชย gain ของหน้าต่าง (spectral.spectrum)
    hp_design(fs);

    // ขอบย่านแบบ log จาก 5 Hz ถึง top · บังคับอย่างน้อยหนึ่งช่องต่อย่าน
    // ⚠️ ที่ 0.78 Hz ต่อช่อง ย่านล่างๆ แคบกว่าหนึ่งช่อง → ถูกดันให้กว้างหนึ่งช่อง ขอบไม่เป็น log จริงช่วงต้น
    int prev = -1;
    for (int k = 0; k <= FEAT_NBANDS; k++) {
        float f = 5.0f * powf(s_top / 5.0f, (float)k / FEAT_NBANDS);
        int b = (int)lroundf(f / s_df);
        if (b <= prev) b = prev + 1;
        if (b > FEAT_N / 2) b = FEAT_N / 2;
        s_band_edge[k] = b;
        prev = b;
    }
    return ESP_OK;
}

static void biquad_pass(float *x, int n, const float *c, int backward)
{
    float z1 = 0, z2 = 0;
    for (int j = 0; j < n; j++) {
        int i = backward ? n - 1 - j : j;
        float in = x[i];
        float y = c[0] * in + z1;
        z1 = c[1] * in - c[3] * y + z2;
        z2 = c[2] * in - c[4] * y;
        x[i] = y;
    }
}

static int cmp_float(const void *a, const void *b)
{
    float d = *(const float *)a - *(const float *)b;
    return (d > 0) - (d < 0);
}

static float band_sum(int k0, int k1)   // ช่อง [k0, k1)
{
    float s = 0;
    for (int k = k0; k < k1; k++) s += s_pow[k];
    return s;
}

static float peak_amp(float target, float tol)
{
    // spectral.peak_near: หาพีคในช่วง [target - tol, target + tol] คืนแอมพลิจูด (ไม่ใช่กำลัง)
    int k0 = (int)ceilf((target - tol) / s_df);
    int k1 = (int)floorf((target + tol) / s_df);
    if (k0 < 0) k0 = 0;
    if (k1 > FEAT_N / 2) k1 = FEAT_N / 2;
    float best = 0;
    for (int k = k0; k <= k1; k++)
        if (s_pow[k] > best) best = s_pow[k];
    return sqrtf(best);
}

void feat_compute(const int16_t *raw, int stride, float lsb_g, float rot_hz, float tol_hz,
                  feat_t *o, uint8_t bands[FEAT_NBANDS], feat_timing_t *t)
{
    const int n = FEAT_N;
    int64_t t0 = esp_timer_get_time();

    // 1. int16 → g · ลบค่าเฉลี่ย · p2p = มัธยฐานของ max-min ในหน้าต่างย่อย 67 ms
    float mean = 0;
    for (int i = 0; i < n; i++) {
        s_x[i] = raw[i * stride] * lsb_g;
        mean += s_x[i];
    }
    mean /= n;
    for (int i = 0; i < n; i++) s_x[i] -= mean;
    int win = (int)(P2P_SUB_S * s_fs);
    if (win < 2) win = 2;
    int nsub = n / win;
    float span[64];
    if (nsub > 64) nsub = 64;
    for (int s = 0; s < nsub; s++) {
        float lo = s_x[s * win], hi = lo;
        for (int i = s * win + 1; i < (s + 1) * win; i++) {
            if (s_x[i] < lo) lo = s_x[i];
            if (s_x[i] > hi) hi = s_x[i];
        }
        span[s] = hi - lo;
    }
    qsort(span, nsub, sizeof(float), cmp_float);
    o->p2p = (nsub % 2) ? span[nsub / 2] : 0.5f * (span[nsub / 2 - 1] + span[nsub / 2]);
    int64_t t1 = esp_timer_get_time();

    // 2. high-pass 10 Hz ไป-กลับ (เลียน sosfiltfilt)
    biquad_pass(s_x, n, s_sos[0], 0);
    biquad_pass(s_x, n, s_sos[1], 0);
    biquad_pass(s_x, n, s_sos[1], 1);
    biquad_pass(s_x, n, s_sos[0], 1);
    int64_t t2 = esp_timer_get_time();

    // 3. rms · kurt (Pearson · ลบค่าเฉลี่ยก่อน · หาร N) · crest
    float m = 0;
    for (int i = 0; i < n; i++) m += s_x[i];
    m /= n;
    float m2 = 0, m4 = 0, amax = 0;
    for (int i = 0; i < n; i++) {
        float d = s_x[i] - m;
        float d2 = d * d;
        m2 += d2;
        m4 += d2 * d2;
        float a = fabsf(s_x[i]);
        if (a > amax) amax = a;
    }
    m2 /= n;
    m4 /= n;
    // rms ของ lowband คิดจาก x (ไม่ลบค่าเฉลี่ยรอบสอง) → mean(x^2) = m2 + m^2
    o->rms = sqrtf(m2 + m * m);
    o->kurt = (m2 > 0) ? m4 / (m2 * m2) : NAN;
    o->crest = (o->rms > 0) ? amax / o->rms : NAN;
    int64_t t3 = esp_timer_get_time();

    // 4. Hann + FFT เชิงซ้อน + กำลังต่อช่อง (แอมพลิจูด × 2 / (N × gain) ตาม spectral.spectrum)
    //    spectral.spectrum ลบค่าเฉลี่ยอีกรอบก่อนคูณหน้าต่าง
    for (int i = 0; i < n; i++) {
        s_c[2 * i] = (s_x[i] - m) * s_win[i];
        s_c[2 * i + 1] = 0;
    }
    dsps_fft2r_fc32(s_c, n);
    dsps_bit_rev_fc32(s_c, n);
    float sc = 2.0f / (n * s_gain);
    float sc2 = sc * sc;
    for (int k = 0; k <= n / 2; k++) {
        float re = s_c[2 * k], im = s_c[2 * k + 1];
        s_pow[k] = (re * re + im * im) * sc2;
    }
    int64_t t4 = esp_timer_get_time();

    // 5. ตัวชี้วัดจากสเปกตรัม + 32 ย่าน
    int k_top = (int)ceilf(s_top / s_df);            // ช่องแรกที่ f >= top
    int k_gt5 = (int)floorf(5.0f / s_df) + 1;         // ช่องแรกที่ f > 5
    int k_ge5 = (int)ceilf(5.0f / s_df);              // ช่องแรกที่ f >= 5
    int k_10r = (int)ceilf(10.0f * rot_hz / s_df);    // ช่องแรกที่ f >= 10 × รอบ
    float total = band_sum(k_gt5, k_top);
    float a1 = peak_amp(rot_hz, tol_hz);
    float a2 = peak_amp(2.0f * rot_hz, tol_hz);
    float rms2 = o->rms * o->rms;
    o->h1_frac = (rms2 > 0) ? (a1 * a1 / 2.0f) / rms2 : NAN;
    o->r21 = (a1 > 0) ? a2 / a1 : NAN;
    o->e_low = band_sum(k_ge5, k_10r) / total;
    o->e_mid = band_sum(k_10r, k_top) / total;
    for (int b = 0; b < FEAT_NBANDS; b++) {
        float db = 10.0f * log10f(band_sum(s_band_edge[b], s_band_edge[b + 1]) + 1e-15f);
        float v = (db - BAND_DB_MIN) * 255.0f / (BAND_DB_MAX - BAND_DB_MIN);
        bands[b] = (uint8_t)(v < 0 ? 0 : v > 255 ? 255 : lroundf(v));
    }
    int64_t t5 = esp_timer_get_time();

    if (t) {
        t->demean = (uint32_t)(t1 - t0);
        t->hp = (uint32_t)(t2 - t1);
        t->moments = (uint32_t)(t3 - t2);
        t->fft = (uint32_t)(t4 - t3);
        t->spec = (uint32_t)(t5 - t4);
    }
}
