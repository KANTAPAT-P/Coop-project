// จับเวลาการคำนวณต่อหน้าต่างบน ESP32 / ESP32-S3 ด้วยข้อมูลสังเคราะห์ — ไม่ต้องมี ADXL345
//
// คำถามที่ตอบ: ESP32-S3 คำนวณตัวชี้วัด 24 ตัว + สเปกตรัมย่อ ทันทุกหน้าต่าง 1.28 s ไหม
// และที่สำคัญกว่า: งานคำนวณทำให้งานอ่าน FIFO (เส้นตาย ~5 ms) ช้าจนข้อมูลหายไหม
//
//   ขั้น 0  SELFTEST  ป้อนไซน์ที่รู้คำตอบ → ตรวจ rms · r21 · h1_frac · ย่านที่สว่างสุด
//                     + แกล้งตั้ง tol_hz แคบกว่าหนึ่งช่อง → h1_frac ต้องเป็น 0 (ตัวตรวจต้องจับได้)
//   ขั้น 1  BENCH1    คำนวณ 50 หน้าต่างติดกัน ไม่มีงานอื่นแทรก → เวลาแยกตามขั้น
//   ขั้น 2  BENCH2    จำลองสถาปัตยกรรมจริง 60 s: task อ่าน (priority สูง) ปลุกทุก 5 ms รับ 16 ตัวอย่าง
//                     ลง double buffer · task คำนวณ (priority ต่ำ) อยู่คอร์เดียวกัน → ถูกแทรกจริง
//                     วัด: อ่านช้าสุดกี่ µs (เกิน 5,000 = FIFO ของจริงจะล้น) · คำนวณไม่ทันกี่หน้าต่าง
//
// ⚠️ ข้อสมมติของขั้น 2: ตั้ง watermark ของ ADXL345 ที่ 16 จาก 32 ช่อง → เหลือเวลา 16 ตัวอย่าง = 5 ms
//    ก่อน FIFO เต็ม · ใช้ esp_timer ปลุกแทนขา INT1 (ของจริงอาจเร็วกว่าเพราะเป็น GPIO interrupt)
//    · ไม่ได้รวมเวลาอ่าน SPI จริง และไม่ได้รวมงานตอบ Modbus (ตามแผนอยู่คอร์ 0)
#include <limits.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_heap_caps.h"
#include "esp_system.h"
#include "esp_idf_version.h"
#include "esp_timer.h"
#include "sdkconfig.h"
#include "features.h"

#define FS          3200.0f
#define LSB_G       0.0039f     // ADXL345 full resolution
#define AXES        3
#define ROT_HZ      20.3125f    // = ช่องที่ 26 พอดี (0.78125 Hz ต่อช่อง) → ไม่มี scalloping ของ Hann
#define TOL_HZ      1.0f        // ต้องกว้างกว่าหนึ่งช่อง (บทเรียน tol_hz ใน CLAUDE.md)
#define BENCH1_WIN  50
#define BENCH2_S    60
#define CHUNK       16          // ตัวอย่างต่อการอ่านหนึ่งครั้ง (= watermark)
#define CHUNK_US    5000        // 16 / 3200 Hz
#ifdef BENCH_INVERT     // แกล้งพัง: task คำนวณขวาง task อ่าน (เหมือนลูปเดียว "อ่าน → คำนวณ") → ต้องเห็น FIFO ล้น
#define READ_PRIO   5
#define CALC_PRIO   20
#else
#define READ_PRIO   20
#define CALC_PRIO   5
#endif
#define BENCH_CORE  1

static int16_t *s_src;          // สัญญาณสังเคราะห์หนึ่งหน้าต่าง (x y z สลับกัน)
static int16_t *s_buf[2];       // double buffer ของ task อ่าน

static uint32_t lcg(void)
{
    static uint32_t s = 12345;
    s = s * 1664525u + 1013904223u;
    return s;
}

static int16_t q(float g)
{
    float v = roundf(g / LSB_G);
    return (int16_t)(v > 32767 ? 32767 : v < -32768 ? -32768 : v);
}

static void make_signal(void)
{
    // x: 1× 0.5 g + 2× 0.25 g · y: 1× 0.3 g · z: แรงโน้มถ่วง 1 g + 1× 0.2 g + 100 Hz 0.05 g (ไฟฟ้า)
    // + สัญญาณรบกวน ±2 LSB ทุกแกน
    for (int i = 0; i < FEAT_N; i++) {
        float t = i / FS;
        float w = 2.0f * (float)M_PI * ROT_HZ * t;
        float nz[3];
        for (int a = 0; a < 3; a++) nz[a] = ((int)(lcg() % 5) - 2) * LSB_G;
        s_src[3 * i + 0] = q(0.5f * sinf(w) + 0.25f * sinf(2 * w) + nz[0]);
        s_src[3 * i + 1] = q(0.3f * sinf(w + 0.7f) + nz[1]);
        s_src[3 * i + 2] = q(1.0f + 0.2f * sinf(w) + 0.05f * sinf(2.0f * (float)M_PI * 100.0f * t) + nz[2]);
    }
}

static int check(const char *name, float got, float exp, float rel)
{
    int ok = fabsf(got - exp) <= rel * fabsf(exp);
    printf("SELFTEST %-10s got %.5f exp %.5f (±%.0f%%) %s\n", name, got, exp, rel * 100, ok ? "PASS" : "FAIL");
    return ok;
}

static int selftest(void)
{
    feat_t f;
    uint8_t b[FEAT_NBANDS];
    int ok = 1;

    feat_compute(s_src + 0, AXES, LSB_G, ROT_HZ, TOL_HZ, &f, b, NULL);
    ok &= check("x.rms", f.rms, sqrtf(0.5f * 0.5f / 2 + 0.25f * 0.25f / 2), 0.03f);
    ok &= check("x.r21", f.r21, 0.5f, 0.05f);
    ok &= check("x.h1_frac", f.h1_frac, 0.8f, 0.05f);
    int best = 0;
    for (int i = 1; i < FEAT_NBANDS; i++) if (b[i] > b[best]) best = i;
    printf("SELFTEST x.p2p %.4f kurt %.3f crest %.3f e_low %.4f e_mid %.4f · ย่านสว่างสุด #%d = %u\n",
           f.p2p, f.kurt, f.crest, f.e_low, f.e_mid, best, b[best]);
    printf("SELFTEST x.bands");
    for (int i = 0; i < FEAT_NBANDS; i++) printf(" %u", b[i]);
    printf("\n");

    // z: ถ้าไม่ลบค่าเฉลี่ย rms จะเกือบ 1 g
    feat_compute(s_src + 2, AXES, LSB_G, ROT_HZ, TOL_HZ, &f, b, NULL);
    ok &= check("z.rms", f.rms, sqrtf(0.2f * 0.2f / 2 + 0.05f * 0.05f / 2), 0.03f);

    // แกล้งพัง: รอบ 20.0 Hz · tol 0.3 Hz → ช่วง [19.7, 20.3] ไม่มีช่องความถี่เลย (ช่องอยู่ที่ 19.53 / 20.31)
    // ตัวชี้วัดต้องได้ 0 เงียบๆ แบบที่เคยเจอใน MAFAULDA — ถ้าไม่ได้ 0 แปลว่าตัวหาพีคไม่ได้ทำงานแบบที่คิด
    feat_compute(s_src + 0, AXES, LSB_G, 20.0f, 0.3f, &f, b, NULL);
    int trap = f.h1_frac < 1e-6f;
    printf("SELFTEST trap tol_hz<1ช่อง h1_frac %.6f (ต้องเป็น 0) %s\n", f.h1_frac, trap ? "PASS" : "FAIL");
    ok &= trap;
    return ok;
}

// ---------- ขั้น 1 ----------
static void bench1(void)
{
    feat_t f;
    uint8_t b[FEAT_NBANDS];
    feat_timing_t t;
    uint64_t st[5] = {0};
    uint32_t wmin = UINT32_MAX, wmax = 0;
    uint64_t wsum = 0;
    for (int w = 0; w < BENCH1_WIN; w++) {
        int64_t t0 = esp_timer_get_time();
        for (int a = 0; a < AXES; a++) {
            feat_compute(s_src + a, AXES, LSB_G, ROT_HZ, TOL_HZ, &f, b, &t);
            st[0] += t.demean; st[1] += t.hp; st[2] += t.moments; st[3] += t.fft; st[4] += t.spec;
        }
        uint32_t d = (uint32_t)(esp_timer_get_time() - t0);
        wsum += d;
        if (d < wmin) wmin = d;
        if (d > wmax) wmax = d;
    }
    int n = BENCH1_WIN * AXES;
    printf("BENCH1 ต่อแกน (เฉลี่ย %d ครั้ง) us: demean+p2p %llu · highpass %llu · moments %llu · fft %llu · spec+bands %llu\n",
           n, st[0] / n, st[1] / n, st[2] / n, st[3] / n, st[4] / n);
    printf("BENCH1 ต่อหน้าต่าง 3 แกน us: min %lu mean %llu max %lu · งบ 1,280,000 us → ใช้ %.2f%%\n",
           (unsigned long)wmin, wsum / BENCH1_WIN, (unsigned long)wmax, 100.0 * wmax / 1280000.0);
}

// ---------- ขั้น 2 ----------
static TaskHandle_t s_reader, s_calc;
static volatile int s_ready = -1, s_busy = 0;
static volatile uint32_t s_overrun = 0, s_windows = 0;
// ความช้าของการอ่านครั้งที่ k = เวลาที่อ่านจริง − กำหนด (t0 + k × 5 ms) · มีเครื่องหมาย
// บทเรียนสองรอบ: (1) uint32 → ค่าติดลบล้นเป็น 4294967178 นับเป็น "ล้น" ทุกครั้ง
//   (2) ulTaskNotifyTake(pdTRUE) รวบสัญญาณปลุกที่ค้างหลายครั้งเป็นครั้งเดียว + เทียบกับ callback ล่าสุด
//       → ตอนแกล้งพัง (คำนวณขวาง 17 ms) วัดได้แค่ 2.6 ms และการอ่านหายไป 92 ครั้งเงียบๆ
//   ตอนนี้: pdFALSE = ปลุกหนึ่งครั้งอ่านหนึ่งครั้ง (ค้างก็อ่านตามทีหลัง) · เทียบกับกำหนดของครั้งนั้นเอง
static volatile int64_t s_t0 = 0;
static volatile uint32_t s_ticks = 0;
static volatile int32_t s_cb_late_max = INT32_MIN, s_cb_late_min = INT32_MAX, s_total_max = INT32_MIN;
static volatile uint32_t s_late_over = 0, s_late_1ms = 0, s_chunks = 0;
static volatile uint32_t s_calc_max = 0;
static volatile uint64_t s_calc_sum = 0;
static volatile int s_stop = 0;

static void tick_cb(void *arg)
{
    int64_t now = esp_timer_get_time();
    uint32_t k = s_ticks;
    if (k == 0) s_t0 = now;
    int32_t late = (int32_t)(now - (s_t0 + (int64_t)k * CHUNK_US));
    if (late > s_cb_late_max) s_cb_late_max = late;
    if (late < s_cb_late_min) s_cb_late_min = late;
    s_ticks = k + 1;
    xTaskNotifyGive(s_reader);
}

static void reader_task(void *arg)
{
    int active = 0, fill = 0, src_pos = 0;
    uint32_t k = 0;
    while (!s_stop) {
        ulTaskNotifyTake(pdFALSE, portMAX_DELAY);
        if (s_stop) break;
        int32_t total = (int32_t)(esp_timer_get_time() - (s_t0 + (int64_t)k * CHUNK_US));
        if (total > s_total_max) s_total_max = total;
        if (total > 1000) s_late_1ms++;
        if (total > CHUNK_US) s_late_over++;
        k++;
        s_chunks = k;
        // "อ่าน FIFO" = คัดลอก 16 ตัวอย่าง × 3 แกนจากสัญญาณสังเคราะห์
        memcpy(&s_buf[active][3 * fill], &s_src[3 * src_pos], sizeof(int16_t) * 3 * CHUNK);
        fill += CHUNK;
        src_pos = (src_pos + CHUNK) % FEAT_N;
        if (fill >= FEAT_N) {
            if (s_busy) {
                s_overrun++;              // หน้าต่างก่อนหน้ายังคำนวณไม่เสร็จ → ทิ้งหน้าต่างนี้
            } else {
                s_ready = active;
                s_busy = 1;
                xTaskNotifyGive(s_calc);
                active ^= 1;
            }
            fill = 0;
        }
    }
    vTaskDelete(NULL);
}

static void calc_task(void *arg)
{
    feat_t f;
    uint8_t b[FEAT_NBANDS];
    while (1) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        int64_t t0 = esp_timer_get_time();
        for (int a = 0; a < AXES; a++)
            feat_compute(s_buf[s_ready] + a, AXES, LSB_G, ROT_HZ, TOL_HZ, &f, b, NULL);
        uint32_t d = (uint32_t)(esp_timer_get_time() - t0);
        if (d > s_calc_max) s_calc_max = d;
        s_calc_sum += d;
        s_windows++;
        s_busy = 0;
    }
}

static void bench2(void)
{
    xTaskCreatePinnedToCore(calc_task, "calc", 4096, NULL, CALC_PRIO, &s_calc, BENCH_CORE);
    xTaskCreatePinnedToCore(reader_task, "reader", 3072, NULL, READ_PRIO, &s_reader, BENCH_CORE);
    esp_timer_handle_t tm;
    const esp_timer_create_args_t args = {.callback = tick_cb, .name = "tick"};
    ESP_ERROR_CHECK(esp_timer_create(&args, &tm));
    ESP_ERROR_CHECK(esp_timer_start_periodic(tm, CHUNK_US));
    for (int s = 1; s <= BENCH2_S; s++) {
        vTaskDelay(pdMS_TO_TICKS(1000));
        if (s % 10 == 0)
            printf("BENCH2 %2d s · หน้าต่าง %lu · ไม่ทัน %lu · กินเส้นตายสูงสุด %ld us\n", s,
                   (unsigned long)s_windows, (unsigned long)s_overrun, (long)s_total_max);
    }
    esp_timer_stop(tm);
    s_stop = 1;
    xTaskNotifyGive(s_reader);
    vTaskDelay(pdMS_TO_TICKS(50));
    uint32_t w = s_windows ? s_windows : 1;
    printf("BENCH2 timer ตื่นคลาดจากกำหนด us: min %ld max %ld · ปลุก %lu ครั้ง อ่าน %lu ครั้ง (ต่างกันได้แค่ครั้งสุดท้าย)\n",
           (long)s_cb_late_min, (long)s_cb_late_max, (unsigned long)s_ticks, (unsigned long)s_chunks);
    printf("BENCH2 การอ่าน %lu ครั้ง · กินเส้นตายสูงสุด %ld us · เกิน 1 ms %lu ครั้ง · เกิน %d us (FIFO ล้น) %lu ครั้ง\n",
           (unsigned long)s_chunks, (long)s_total_max, (unsigned long)s_late_1ms, CHUNK_US,
           (unsigned long)s_late_over);
    printf("BENCH2 คำนวณ %lu หน้าต่าง · เฉลี่ย %llu us · ช้าสุด %lu us (รวมเวลาที่ถูก task อ่านแทรก) · ไม่ทัน %lu หน้าต่าง\n",
           (unsigned long)s_windows, s_calc_sum / w, (unsigned long)s_calc_max, (unsigned long)s_overrun);
}

void app_main(void)
{
    vTaskDelay(pdMS_TO_TICKS(500));   // ให้ log บูตพิมพ์จบก่อน
#ifdef CONFIG_COMPILER_OPTIMIZATION_PERF
    const char *opt = "-O2";
#else
    const char *opt = "ไม่ใช่ -O2 (ตัวเลขช้ากว่าตัวจริง)";
#endif
#ifdef BENCH_INVERT
    printf("\nBENCH *** BENCH_INVERT: priority กลับด้าน (แกล้งพัง) ***\n");
#endif
    printf("\nBENCH target %s · cpu %d MHz · idf %s · opt %s\n", CONFIG_IDF_TARGET,
           CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ, esp_get_idf_version(), opt);

    // 🚨 ต้องมี MALLOC_CAP_8BIT: INTERNAL อย่างเดียวบน ESP32 อาจได้ IRAM ซึ่งเข้าถึงได้ทีละ 32 บิตเท่านั้น
    //    เขียน int16 ลงไป = LoadStoreError panic (เจอจริงรอบแรก · EXCVADDR 0x4008a79c)
    const uint32_t caps = MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT;
    s_src = heap_caps_malloc(sizeof(int16_t) * 3 * FEAT_N, caps);
    s_buf[0] = heap_caps_malloc(sizeof(int16_t) * 3 * FEAT_N, caps);
    s_buf[1] = heap_caps_malloc(sizeof(int16_t) * 3 * FEAT_N, caps);
    esp_err_t err = feat_init(FS);
    if (!s_src || !s_buf[0] || !s_buf[1] || err != ESP_OK) {
        printf("BENCH_FAIL init (%s)\n", esp_err_to_name(err));
        return;
    }
    printf("BENCH ram ตัวชี้วัด %u B + raw 3 × %u B · heap ภายในเหลือ %u B\n", (unsigned)feat_ram_bytes(),
           (unsigned)(sizeof(int16_t) * 3 * FEAT_N), (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL));
    make_signal();

    if (!selftest()) {
        printf("BENCH_FAIL selftest — ตัวเลขเวลาไม่มีความหมายถ้าคำนวณผิด\n");
        return;
    }
    bench1();
    bench2();
    printf("BENCH heap ภายในต่ำสุดตลอดการรัน %u B\n",
           (unsigned)heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL));
    printf("BENCH_DONE\n");
}
