// vib_node: ADXL345 → ESP32-S3 · อ่าน FIFO ต่อเนื่อง ประกอบหน้าต่าง 4,096 ตัวอย่าง → พิมพ์สรุป + ตอบ Modbus
//
// ขั้นที่ 1 (อ่านเซ็นเซอร์) + ขั้นที่ 3 (Modbus slave) · ยังไม่มี: ตัวชี้วัดครบ 24 ตัว (features.c · ขั้น 2)
//   → ตอนนี้ส่งแค่ p2p กับ rms ต่อแกน ช่องอื่นเป็น NaN · ส่ง raw ทาง USB (ขั้น 4)
// เป้าของขั้น 1 คือพิสูจน์ว่า "ข้อมูลที่เข้ามาครบและถูก" ก่อนจะเอาไปคำนวณอะไรทั้งนั้น
//
// ลำดับตอนบูต
//   0. อ่านค่าตั้ง Modbus จาก NVS → เตรียมตาราง register → เปิด UART (master ถามได้ทันที เห็น SENSOR_OK = 0)
//   1. อ่าน DEVID ซ้ำจนได้ 0xE5 (ไม่ได้ = สายผิด · วนรอ ไม่รีบูต)
//   2. self-test → พิมพ์ผลต่างต่อแกน (ทิศต้องเป็น X+ · Y− · Z+)
//   3. เริ่ม stream 3,200 Hz · watermark 16 → task อ่าน (priority สูง · ปลุกด้วย INT1)
//   4. ทุกหน้าต่าง: พิมพ์ fs ที่วัดได้ · FIFO ล้น · ค่าซ้ำ · ตัดยอด · ค่าเฉลี่ย (แรงโน้มถ่วง) · rms
//      แล้วเขียนผลลงตาราง register ทั้งบล็อกภายใต้ lock เดียวกับ task Modbus (กันอ่านฉีก)
//
// ตรวจวันแรก (บอร์ดวางนิ่ง หน้าโมดูลหงายขึ้น): |mean| ≈ 1.00 g · ovf = 0 · fs ≈ 3,200 (⬜ ความคลาดของ ODR
// ไม่มีใน datasheet → วัดเอง) · rms ไม่กี่ mg = พื้น noise · dup ≈ 0
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "driver/gpio.h"
#include "driver/spi_master.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "adxl345.h"
#include "config.h"
#include "mb_slave.h"
#include "regmap.h"

static const char *TAG = "vib";

#define AXES 3

// ---------------------------------------------------------------- ข้อมูลหนึ่งหน้าต่าง
typedef struct {
    uint32_t seq;           // เริ่ม 1 · ตรงกับ window_counter ในตาราง Modbus
    int64_t  t_end_us;      // เวลาที่ตัวอย่างสุดท้ายถูกอ่านออกจาก FIFO (นาฬิกา ESP32)
    float    fs_win;        // 4,096 ÷ เวลาระหว่างหน้าต่างก่อนหน้ากับหน้าต่างนี้ · คลาด ± หนึ่งรอบอ่าน (~0.4%)
    uint16_t n;             // ต้องเป็น WINDOW_N เสมอ (หน้าต่างประกอบจนเต็มเท่านั้น)
    uint16_t overrun;       // จำนวนรอบอ่านที่เห็นบิต OVERRUN ในหน้าต่างนี้ → ต้องทิ้งหน้าต่าง
    uint16_t clip;          // ตัวอย่างที่ชนเพดาน ±16 g
    uint16_t dup;           // ตัวอย่างที่ x y z เท่ากับตัวก่อนหน้าทุกแกน (FIFO ไม่เลื่อน / ODR ไม่จริง)
    uint16_t entries_max;   // FIFO มีค้างมากสุดกี่ช่องตอนเริ่มอ่าน (เข้าใกล้ 32 = เกือบล้น)
    uint32_t gap_max_us;    // ระยะห่างมากสุดระหว่างรอบอ่าน (เกิน ~10 ms = FIFO ของจริงล้นได้)
    uint16_t wake_timeout;  // รอบที่ตื่นเพราะหมดเวลา ไม่ใช่เพราะ INT1 (ขอบหาย / สาย INT1 ไม่ได้ต่อ)
    bool     warmup;        // หน้าต่างแรกหลังเริ่ม stream → ทิ้ง
    uint8_t  buf;           // บัฟเฟอร์ไหน (0 / 1)
    uint64_t total;         // จำนวนตัวอย่างสะสม ณ ตัวอย่างสุดท้ายของหน้าต่างนี้ (ใช้คำนวณ fs ระยะยาว)
} window_t;

static int16_t *s_win[2];               // [AXES][WINDOW_N] ต่อบัฟเฟอร์ · อยู่ใน SRAM ภายใน
static volatile bool s_busy[2];         // task คำนวณยังใช้บัฟเฟอร์นี้อยู่
static QueueHandle_t s_q;
static TaskHandle_t s_acq_task;

// สถิติสะสมตั้งแต่เริ่ม stream (อ่านจาก task คำนวณ · ค่าที่อ่านอาจช้าไปหนึ่งรอบ ไม่เป็นไร)
static volatile uint64_t s_samples_total;
static volatile int64_t  s_t_first_us;
static volatile int      s_first_n;      // จำนวนตัวอย่างในก้อนแรก (ถูกอ่าน ณ เวลา s_t_first_us)
static volatile uint32_t s_overrun_total, s_dropped_windows, s_spi_err;
static uint16_t s_boot_count;            // จาก NVS · ส่งออกที่ input register 90

// ISR ของขา INT1 (FIFO ถึง watermark) — แค่ปลุก task อ่าน ห้ามคุย SPI ใน ISR
static void IRAM_ATTR int1_isr(void *arg)
{
    BaseType_t hp = pdFALSE;
    vTaskNotifyGiveFromISR(s_acq_task, &hp);
    if (hp) portYIELD_FROM_ISR();
}

// ---------------------------------------------------------------- task อ่าน
// ตื่นด้วย INT1 แล้วอ่าน FIFO "จนหมดที่ค้าง" ทุกครั้ง → จำนวนครั้งที่ถูกปลุกไม่มีผลต่อข้อมูล
// จึงใช้ ulTaskNotifyTake(pdTRUE) ได้ (ต่างจาก bench_features ที่หนึ่งการปลุก = อ่านหนึ่งก้อนตายตัว)
// ข้อมูลหายตรวจจาก บิต OVERRUN ของชิปเอง ไม่ใช่จากการนับการปลุก
//
// 🚨 INT1 ของ watermark เป็นระดับ (ค้างสูงตราบที่ FIFO ≥ watermark) แต่ ISR ตั้งเป็นขอบขึ้น
//    ถ้าวันหนึ่งอ่านไม่ลงต่ำกว่า watermark ขาจะค้างสูง ไม่มีขอบใหม่ → task ไม่ตื่นอีกเลย
//    กันด้วย timeout WAKE_TIMEOUT_MS (สั้นกว่าเวลาที่ FIFO เต็ม 10 ms) + นับ wake_timeout ให้เห็น
static void acq_task(void *arg)
{
    adxl345_raw_t chunk[ADXL345_FIFO_MAX];
    int cur = 0, pos = 0;
    uint32_t seq = 0;
    int64_t t_prev_end = 0, t_prev_drain = 0;
    adxl345_raw_t last = {INT16_MIN, INT16_MIN, INT16_MIN};
    window_t w = {0};

    // วนตลอดไป: รอ INT1 (หรือหมดเวลา) → อ่าน FIFO → ใส่ตัวอย่างลงหน้าต่าง
    for (;;) {
        // woke = 0 → ตื่นเพราะหมดเวลา ไม่ใช่เพราะ INT1
        uint32_t woke = ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(WAKE_TIMEOUT_MS));
        uint8_t src = 0;
        int entries = 0;
        int n = adxl345_drain(chunk, ADXL345_FIFO_MAX, &src, &entries);
        int64_t now = esp_timer_get_time();
        if (n < 0) { s_spi_err++; continue; }        // SPI พลาด → นับ แล้วรอรอบหน้า

        if (!woke) w.wake_timeout++;
        // ระยะห่างจากรอบอ่านก่อนหน้า (ยิ่งห่าง FIFO ยิ่งใกล้ล้น)
        if (t_prev_drain) {
            uint32_t gap = (uint32_t)(now - t_prev_drain);
            if (gap > w.gap_max_us) w.gap_max_us = gap;
        }
        t_prev_drain = now;
        if (entries > w.entries_max) w.entries_max = entries;
        if (src & ADXL345_INT_OVERRUN) { w.overrun++; s_overrun_total++; }   // ชิปบอกว่ามีตัวอย่างถูกเขียนทับ
        if (n == 0) continue;                         // FIFO ว่าง (ตื่นเพราะหมดเวลา) → ไม่มีอะไรใส่
        if (!s_t_first_us) { s_t_first_us = now; s_first_n = n; }
        s_samples_total += n;

        int16_t *b = s_win[cur];
        // วนทุกตัวอย่างในก้อนนี้: ตรวจซ้ำ/ตัดยอด → เขียนลงหน้าต่าง → ถ้าหน้าต่างเต็มส่งให้ task สรุป
        for (int i = 0; i < n; i++) {
            const adxl345_raw_t *s = &chunk[i];
            if (s->x == last.x && s->y == last.y && s->z == last.z) w.dup++;   // เท่าตัวก่อนทุกแกน = น่าจะซ้ำ
            last = *s;
            if (s->x >= ADXL345_RAW_MAX || s->x <= ADXL345_RAW_MIN ||
                s->y >= ADXL345_RAW_MAX || s->y <= ADXL345_RAW_MIN ||
                s->z >= ADXL345_RAW_MAX || s->z <= ADXL345_RAW_MIN) w.clip++;   // ชนเพดาน ±16 g แกนใดแกนหนึ่ง
            b[0 * WINDOW_N + pos] = s->x;
            b[1 * WINDOW_N + pos] = s->y;
            b[2 * WINDOW_N + pos] = s->z;
            if (++pos < WINDOW_N) continue;           // หน้าต่างยังไม่เต็ม → ตัวอย่างถัดไป

            // หน้าต่างเต็ม · ตัวอย่างที่เหลือในก้อนนี้ไปขึ้นหน้าต่างถัดไป
            seq++;
            w.seq = seq;
            w.n = WINDOW_N;
            w.t_end_us = now;
            w.fs_win = t_prev_end ? (float)(WINDOW_N * 1e6 / (double)(now - t_prev_end)) : NAN;
            w.warmup = (seq == 1);
            w.buf = (uint8_t)cur;
            w.total = s_samples_total - (uint64_t)(n - 1 - i);
            t_prev_end = now;

            int next = cur ^ 1;
            if (s_busy[next]) {
                // task คำนวณยังไม่ปล่อยบัฟเฟอร์อีกอัน → ทิ้งหน้าต่างนี้ เขียนทับบัฟเฟอร์เดิม (ห้ามเขียนทับอันที่กำลังคำนวณ)
                s_dropped_windows++;
            } else {
                s_busy[cur] = true;
                xQueueSend(s_q, &w, 0);
                cur = next;
                b = s_win[cur];
            }
            pos = 0;
            memset(&w, 0, sizeof w);
        }
    }
}

// ---------------------------------------------------------------- task สรุป (แทนที่ด้วยตัวชี้วัด 24 ตัวในขั้นถัดไป)
// รอหน้าต่างที่เต็มจากคิว → อ่านความเร็วรอบที่ master ให้มา → คำนวณ mean / rms / p2p ต่อแกน
// → ปล่อยบัฟเฟอร์ → เขียนผลลงตาราง register (ถือ lock) → พิมพ์หนึ่งบรรทัด
static void summarize_task(void *arg)
{
    window_t w;
    const float bin_hz = 3200.0f / WINDOW_N;   // ความละเอียดความถี่ 0.78 Hz · tol_hz ห้ามแคบกว่านี้ (บทเรียน tol_hz)
    for (;;) {
        xQueueReceive(s_q, &w, portMAX_DELAY);
        int64_t t0 = esp_timer_get_time();

        // อ่านค่าที่ master เขียนไว้ "ครั้งเดียวต่อหน้าต่าง" ตอนเริ่มคำนวณ → ทั้งหน้าต่างใช้ค่าชุดเดียวกัน
        bool rot_missing, tol_clamped;
        mb_lock();
        float rot = rm_rot_hint((uint64_t)(t0 / 1000), &rot_missing);
        float tol = rm_tol_hz(bin_hz, &tol_clamped);
        mb_unlock();
        (void)tol;                  // ⬜ ยังไม่มีตัวชี้วัดที่ใช้ (h1_frac · r21 · e_low · e_mid มาในขั้น 2)

        const int16_t *b = s_win[w.buf];
        float mean[AXES], rms[AXES], p2p[AXES];
        // วนทีละแกน (x y z)
        for (int a = 0; a < AXES; a++) {
            const int16_t *x = &b[a * WINDOW_N];
            int64_t sum = 0;
            int16_t lo = INT16_MAX, hi = INT16_MIN;
            // รอบแรก: ผลรวม (หาค่าเฉลี่ย) + ค่าต่ำสุด/สูงสุด (หา p2p)
            for (int i = 0; i < WINDOW_N; i++) {
                sum += x[i];
                if (x[i] < lo) lo = x[i];
                if (x[i] > hi) hi = x[i];
            }
            double m = (double)sum / WINDOW_N;
            double ss = 0;          // ลบค่าเฉลี่ยก่อนยกกำลัง (ตัด 1 g ออก · นิยามเดียวกับ lowband.py)
            for (int i = 0; i < WINDOW_N; i++) { double d = x[i] - m; ss += d * d; }
            mean[a] = (float)m * ADXL345_LSB_G;
            rms[a] = (float)sqrt(ss / WINDOW_N) * ADXL345_LSB_G;
            p2p[a] = (float)(hi - lo) * ADXL345_LSB_G;
        }
        s_busy[w.buf] = false;      // คำนวณจากบัฟเฟอร์เสร็จแล้ว → task อ่านใช้ต่อได้ (พิมพ์ทีหลังเพราะ printf ช้า)
        uint32_t compute_us = (uint32_t)(esp_timer_get_time() - t0);

        // ประกอบบล็อกการวัดของหน้าต่างนี้ (ตัวชี้วัดที่ยังไม่ได้คำนวณ = NaN ไม่ใช่ 0 → master แยกได้ว่า "ไม่มีค่า")
        rm_window_t rw = {
            .counter = w.seq, .end_ms = (uint32_t)(w.t_end_us / 1000), .samples = w.n, .fs = w.fs_win,
            .rot_used = rot_missing ? NAN : rot, .clip = w.clip,
        };
        rw.status = ST_SENSOR_OK;                           // ถึงตรงนี้ได้ = DEVID ผ่านแล้ว
        if (w.overrun) rw.status |= ST_FIFO_OVERRUN;        // ตัวอย่างหายในหน้าต่างนี้ → master ต้องทิ้ง
        if (w.n < WINDOW_N) rw.status |= ST_SHORT_WINDOW;   // (ตอนนี้ไม่เกิด · หน้าต่างประกอบจนเต็มเท่านั้น)
        if (rot_missing) rw.status |= ST_ROT_MISSING;
        if (w.clip) rw.status |= ST_CLIPPED;
        if (w.warmup) rw.status |= ST_WARMUP;
        if (tol_clamped) rw.status |= ST_TOL_CLAMPED;
        // วนทีละแกน: ใส่ค่าเฉลี่ย · ตั้งตัวชี้วัดทั้งหมดเป็น NaN ก่อน แล้วเติมเฉพาะที่คำนวณแล้ว
        for (int a = 0; a < AXES; a++) {
            rw.mean[a] = mean[a];
            for (int k = 0; k < RM_FEATS; k++) rw.feat[a][k] = NAN;
            rw.feat[a][0] = p2p[a];     // ลำดับเดียวกับ lowband.FEATURES: 0 = p2p · 1 = rms
            rw.feat[a][1] = rms[a];
        }
        // เขียนทั้งบล็อกในครั้งเดียวภายใต้ lock → คำขอของ master เห็นหน้าต่างเก่าทั้งชุดหรือใหม่ทั้งชุด
        mb_lock();
        rm_set_window(&rw);
        rm_set_diag(s_overrun_total, mb_rx_err(), compute_us, s_boot_count,
                    (uint16_t)esp_reset_reason(), (uint16_t)(esp_get_free_heap_size() / 1024));
        mb_unlock();

        float gmag = sqrtf(mean[0] * mean[0] + mean[1] * mean[1] + mean[2] * mean[2]);
        int64_t span = w.t_end_us - s_t_first_us;
        // ทั้งสองปลายวัดที่เวลาอ่าน FIFO · คลาด ≤ หนึ่งก้อน (~16 ตัวอย่าง) ต่อปลาย → ยิ่งรันนานยิ่งแม่น
        double fs_long = span > 0 ? (double)(w.total - (uint64_t)s_first_n) * 1e6 / (double)span : NAN;
        printf("W seq=%lu fs=%.1f fs_long=%.2f ovf=%u dup=%u clip=%u ent_max=%u gap_max=%luus wto=%u%s | "
               "mean=(%+.3f %+.3f %+.3f) |g|=%.3f | rms_mg=(%.2f %.2f %.2f) p2p_mg=(%.0f %.0f %.0f) | "
               "tot_ovf=%lu drop=%lu spi_err=%lu\n",
               (unsigned long)w.seq, w.fs_win, fs_long, w.overrun, w.dup, w.clip, w.entries_max,
               (unsigned long)w.gap_max_us, w.wake_timeout, w.warmup ? " WARMUP" : "",
               mean[0], mean[1], mean[2], gmag,
               rms[0] * 1e3f, rms[1] * 1e3f, rms[2] * 1e3f,
               p2p[0] * 1e3f, p2p[1] * 1e3f, p2p[2] * 1e3f,
               (unsigned long)s_overrun_total, (unsigned long)s_dropped_windows, (unsigned long)s_spi_err);
    }
}

// ---------------------------------------------------------------- บูต
// อ่าน DEVID ซ้ำทุก 2 s จนได้ 0xE5 · ไม่รีบูต เพื่อให้แก้สายระหว่างบอร์ดเปิดอยู่ได้ (ปิดไฟก่อนต่อสาย)
static void wait_for_sensor(void)
{
    for (int tries = 1;; tries++) {
        uint8_t id = adxl345_devid();
        if (id == ADXL345_DEVID_VALUE) {      // เจอชิปแล้ว
            ESP_LOGI(TAG, "DEVID = 0x%02X ✅", id);
            return;
        }
        // 0x00 / 0xFF = MISO ไม่มีใครขับ (สาย SDO/MISO ขาด · ไม่มีไฟ · CS ผิดขา) · ค่าอื่น = สายสลับ / SPI mode ผิด
        ESP_LOGE(TAG, "DEVID = 0x%02X (ต้องเป็น 0xE5) ครั้งที่ %d · ตรวจสาย CS=%d MOSI(SDA)=%d SCLK(SCL)=%d MISO(SDO)=%d · ไฟ 3V3",
                 id, tries, PIN_CS, PIN_MOSI, PIN_SCLK, PIN_MISO);
        vTaskDelay(pdMS_TO_TICKS(2000));
    }
}

// รัน self-test แล้วพิมพ์ผล · ไม่ผ่านก็ทำงานต่อ (แค่เตือน) เพราะการขยับบอร์ดระหว่างวัดก็ทำให้ไม่ผ่านได้
static void run_self_test(void)
{
    float d[3];
    esp_err_t err = adxl345_self_test(d, SELF_TEST_AVG);
    if (err != ESP_OK) {                     // คุย SPI / รอข้อมูลไม่สำเร็จ
        ESP_LOGE(TAG, "self-test วัดไม่สำเร็จ: %s", esp_err_to_name(err));
        return;
    }
    // ทิศตาม datasheet: X บวก · Y ลบ · Z บวก · ขนาดขึ้นกับไฟเลี้ยง (⬜ ช่วงค่าจริงจาก datasheet)
    // เกณฑ์ 0.1 g ตั้งต่ำกว่าค่าต่ำสุดที่จำได้ (~0.2 g ที่ 2.5 V) โดยเจตนา → จับได้แค่ "ไม่ตอบสนองเลย / ทิศกลับ"
    bool ok = d[0] > 0.1f && d[1] < -0.1f && d[2] > 0.1f;
    ESP_LOGI(TAG, "self-test Δ = X %+.3f · Y %+.3f · Z %+.3f g → %s", d[0], d[1], d[2],
             ok ? "ทิศถูก ✅" : "⚠️ ทิศ/ขนาดไม่เข้าเค้า (เซ็นเซอร์ถูกขยับระหว่างวัด? ชิปเสีย?)");
}

// จุดเริ่ม: จองบัฟเฟอร์ → เปิด Modbus → เปิด SPI → รอเซ็นเซอร์ → self-test → ตั้งขา INT1 → เริ่ม task → เริ่ม stream
void app_main(void)
{
    ESP_LOGI(TAG, "vib_node · window %d @ ODR code 0x%02X · watermark %d · SPI %d Hz",
             WINDOW_N, ODR_CODE, FIFO_WATERMARK, SPI_CLOCK_HZ);

    // จอง double buffer สองชุด (ชุดละ 3 แกน × 4,096 × int16 = 24 kB)
    for (int k = 0; k < 2; k++) {
        // 🚨 ต้องมี MALLOC_CAP_8BIT · INTERNAL อย่างเดียวอาจได้ IRAM ซึ่งเขียน int16 ไม่ได้ (บทเรียน bench_features)
        s_win[k] = heap_caps_malloc(AXES * WINDOW_N * sizeof(int16_t), MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
        if (!s_win[k]) {
            ESP_LOGE(TAG, "จองบัฟเฟอร์ไม่ได้");
            return;
        }
    }
    s_q = xQueueCreate(2, sizeof(window_t));

    // Modbus ขึ้นก่อนรอเซ็นเซอร์ → ถ้าสาย SPI ผิด master ยังถามได้และเห็น SENSOR_OK = 0 แทนที่จะ timeout เงียบๆ
    rm_settings_t st;
    mb_settings_load(&st, &s_boot_count);
    rm_init(&st, FW_VERSION, WINDOW_N, 3200, 16);
    esp_err_t mb_err = mb_slave_start(&st);
    if (mb_err != ESP_OK) {                 // เปิด UART ไม่ได้ → ยังวัดและพิมพ์ต่อได้ แค่ไม่มี Modbus
        ESP_LOGE(TAG, "เปิด Modbus ไม่สำเร็จ (%s)", esp_err_to_name(mb_err));
    }

    adxl345_bus_t bus = {
        .host = SPI2_HOST, .pin_cs = PIN_CS, .pin_mosi = PIN_MOSI,
        .pin_sclk = PIN_SCLK, .pin_miso = PIN_MISO, .clock_hz = SPI_CLOCK_HZ,
    };
    ESP_ERROR_CHECK(adxl345_open(&bus));
    wait_for_sensor();
    run_self_test();

    // INT1: push-pull active high · pull-down กันขาลอยตอนถอดเซ็นเซอร์ (ขอบปลอม)
    gpio_config_t io = {
        .pin_bit_mask = 1ULL << PIN_INT1,
        .mode = GPIO_MODE_INPUT,
        .pull_down_en = GPIO_PULLDOWN_ENABLE,
        .intr_type = GPIO_INTR_POSEDGE,
    };
    ESP_ERROR_CHECK(gpio_config(&io));
    ESP_ERROR_CHECK(gpio_install_isr_service(0));

    xTaskCreatePinnedToCore(summarize_task, "summ", 6144, NULL, SUMM_PRIO, NULL, ACQ_CORE);
    xTaskCreatePinnedToCore(acq_task, "acq", 4096, NULL, ACQ_PRIO, &s_acq_task, ACQ_CORE);
    ESP_ERROR_CHECK(gpio_isr_handler_add(PIN_INT1, int1_isr, NULL));

    esp_err_t err = adxl345_start_stream(ODR_CODE, FIFO_WATERMARK);
    if (err != ESP_OK) {                    // ตั้งค่า register ไม่สำเร็จ → ไม่เริ่มวัด
        ESP_LOGE(TAG, "เริ่ม stream ไม่สำเร็จ (%s) · register อ่านกลับไม่ตรง = สาย MISO/MOSI มีปัญหา", esp_err_to_name(err));
        return;
    }
    ESP_LOGI(TAG, "เริ่ม stream แล้ว · หน้าต่างแรกใน ~%.2f s", WINDOW_N / 3200.0);
}
