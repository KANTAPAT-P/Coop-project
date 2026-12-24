// ไดรเวอร์ ADXL345 (SPI 4 สาย) — ดูข้อตกลงใน adxl345.h
#include "adxl345.h"

#include <string.h>
#include "driver/spi_master.h"
#include "esp_log.h"
#include "esp_rom_sys.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "adxl345";

// แผนที่ register (datasheet ตาราง 19 · ⬜ ยืนยัน)
#define REG_DEVID        0x00
#define REG_BW_RATE      0x2C
#define REG_POWER_CTL    0x2D
#define REG_INT_ENABLE   0x2E
#define REG_INT_MAP      0x2F
#define REG_INT_SOURCE   0x30
#define REG_DATA_FORMAT  0x31
#define REG_DATAX0       0x32   // X0 X1 Y0 Y1 Z0 Z1 (little-endian · ต้องอ่านทั้ง 6 ไบต์ในครั้งเดียว)
#define REG_FIFO_CTL     0x38
#define REG_FIFO_STATUS  0x39

#define SPI_READ         0x80   // บิต 7 = อ่าน
#define SPI_MB           0x40   // บิต 6 = หลายไบต์ (ที่อยู่เลื่อนเอง)

#define POWER_MEASURE    0x08
// DATA_FORMAT: SELF_TEST(7) SPI(6)=0 → 4 สาย · INT_INVERT(5)=0 → active high · FULL_RES(3)=1 · Range(1:0)=11 → ±16 g
#define FMT_FULLRES_16G  0x0B
#define FMT_SELF_TEST    0x80
#define FIFO_BYPASS      0x00
#define FIFO_STREAM      0x80   // FIFO_MODE(7:6) = 10

static spi_device_handle_t s_dev;

// ส่งหนึ่งธุรกรรม SPI: ไบต์คำสั่ง (ที่อยู่ + บิตอ่าน/หลายไบต์) ตามด้วยข้อมูล n ไบต์
// tx = ข้อมูลที่จะเขียน (NULL = ส่งศูนย์) · rx = ที่เก็บข้อมูลที่อ่านได้ (NULL = ไม่สนใจ)
static esp_err_t xfer(uint8_t cmd, const uint8_t *tx, uint8_t *rx, int n)
{
    // บัฟเฟอร์เล็ก บน stack · ไม่ใช้ DMA (ปิดไว้ใน bus config) → polling เร็วสุด ไม่มี context switch
    uint8_t t[8] = {0}, r[8] = {0};
    if (n > 7) return ESP_ERR_INVALID_SIZE;     // บัฟเฟอร์ 8 ไบต์ = คำสั่ง 1 + ข้อมูลสูงสุด 7
    t[0] = cmd;
    if (tx) memcpy(&t[1], tx, n);
    spi_transaction_t tr = {
        .length = 8 * (n + 1),
        .tx_buffer = t,
        .rx_buffer = r,
    };
    esp_err_t err = spi_device_polling_transmit(s_dev, &tr);
    if (err == ESP_OK && rx) memcpy(rx, &r[1], n);    // ไบต์แรกที่อ่านได้ตรงกับช่วงส่งคำสั่ง = ขยะ ข้ามไป
    return err;
}

// อ่าน register หนึ่งตัว
esp_err_t adxl345_read_reg(uint8_t reg, uint8_t *val)
{
    return xfer(SPI_READ | reg, NULL, val, 1);
}

// เขียน register หนึ่งตัว (บิต 7 = 0 คือเขียน)
esp_err_t adxl345_write_reg(uint8_t reg, uint8_t val)
{
    return xfer(reg & 0x3F, &val, NULL, 1);
}

// เขียนแล้วอ่านกลับมาเทียบ (เหตุผลอยู่ใน adxl345.h)
esp_err_t adxl345_write_verify(uint8_t reg, uint8_t val)
{
    esp_err_t err = adxl345_write_reg(reg, val);
    if (err != ESP_OK) return err;
    uint8_t back = 0;
    err = adxl345_read_reg(reg, &back);
    if (err != ESP_OK) return err;
    if (back != val) {                         // อ่านกลับไม่ตรง = สายมีปัญหา / ชิปไม่ได้รับคำสั่ง
        ESP_LOGE(TAG, "reg 0x%02X: เขียน 0x%02X อ่านกลับได้ 0x%02X", reg, val, back);
        return ESP_ERR_INVALID_RESPONSE;
    }
    return ESP_OK;
}

// อ่านรหัสชิป · SPI ล้มเหลวคืน 0 (เหมือนสายขาด)
uint8_t adxl345_devid(void)
{
    uint8_t v = 0;
    if (adxl345_read_reg(REG_DEVID, &v) != ESP_OK) return 0;
    return v;
}

// เปิดบัส SPI แล้วเพิ่ม ADXL345 เป็นอุปกรณ์บนบัส (ยังไม่ได้คุยกับชิป)
esp_err_t adxl345_open(const adxl345_bus_t *bus)
{
    spi_bus_config_t bc = {
        .mosi_io_num = bus->pin_mosi,
        .miso_io_num = bus->pin_miso,
        .sclk_io_num = bus->pin_sclk,
        .quadwp_io_num = -1,
        .quadhd_io_num = -1,
        .max_transfer_sz = 16,
    };
    esp_err_t err = spi_bus_initialize(bus->host, &bc, SPI_DMA_DISABLED);
    if (err != ESP_OK) return err;
    spi_device_interface_config_t dc = {
        .mode = 3,                      // CPOL = 1 · CPHA = 1 (datasheet รูปไทม์มิ่ง SPI)
        .clock_speed_hz = bus->clock_hz,
        .spics_io_num = bus->pin_cs,
        .queue_size = 1,
    };
    return spi_bus_add_device(bus->host, &dc, &s_dev);
}

// รวมสองไบต์แบบ little-endian (ไบต์ต่ำก่อน) เป็น int16 มีเครื่องหมาย
static int16_t le16(const uint8_t *p)
{
    return (int16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

// อ่านหนึ่งตัวอย่าง (x y z) ในธุรกรรมเดียว 6 ไบต์ · แยกอ่านทีละแกน = ได้ค่าคนละตัวอย่างปนกัน
static esp_err_t read_xyz(adxl345_raw_t *s)
{
    uint8_t b[6];
    esp_err_t err = xfer(SPI_READ | SPI_MB | REG_DATAX0, NULL, b, 6);
    if (err != ESP_OK) return err;
    s->x = le16(&b[0]);
    s->y = le16(&b[2]);
    s->z = le16(&b[4]);
    return ESP_OK;
}

// หยุดวัด (POWER_CTL = 0) · ต้องอยู่ในโหมดนี้ตอนเปลี่ยนค่าตั้ง
esp_err_t adxl345_standby(void)
{
    return adxl345_write_verify(REG_POWER_CTL, 0x00);
}

// เฉลี่ย n ตัวอย่างแบบรอ DATA_READY (ใช้ตอน self-test เท่านั้น)
static esp_err_t average(int n, float avg[3])
{
    double acc[3] = {0};
    // วนเก็บ n ตัวอย่าง: แต่ละตัวรอบิต DATA_READY ก่อน (ไม่งั้นอ่านค่าเดิมซ้ำ)
    for (int i = 0; i < n; i++) {
        uint8_t src = 0;
        int guard = 0;
        // รอข้อมูลใหม่ทีละ 1 ms ไม่เกิน 100 ครั้ง
        do {
            if (adxl345_read_reg(REG_INT_SOURCE, &src) != ESP_OK) return ESP_FAIL;
            if (!(src & ADXL345_INT_DATA_READY)) vTaskDelay(1);
        } while (!(src & ADXL345_INT_DATA_READY) && ++guard < 100);
        if (guard >= 100) return ESP_ERR_TIMEOUT;   // ไม่มีข้อมูลใหม่เลย 100 ms ที่ 100 Hz = ผิดปกติ
        adxl345_raw_t s;
        if (read_xyz(&s) != ESP_OK) return ESP_FAIL;
        acc[0] += s.x; acc[1] += s.y; acc[2] += s.z;
    }
    for (int k = 0; k < 3; k++) avg[k] = (float)(acc[k] / n) * ADXL345_LSB_G;
    return ESP_OK;
}

// self-test: เฉลี่ยตอนปกติ → เปิดแรงทดสอบภายในชิป → เฉลี่ยอีกรอบ → ผลต่าง = ชิปตอบสนองไหม
// ทุกขั้นถ้าพลาดจะกลับทันที (แต่ปิด self-test ให้เสมอหลังเปิดไปแล้ว)
esp_err_t adxl345_self_test(float delta_g[3], int n_avg)
{
    float off[3], on[3];
    esp_err_t err;
    if ((err = adxl345_standby()) != ESP_OK) return err;
    if ((err = adxl345_write_verify(REG_FIFO_CTL, FIFO_BYPASS)) != ESP_OK) return err;
    if ((err = adxl345_write_verify(REG_BW_RATE, ADXL345_RATE_100)) != ESP_OK) return err;
    if ((err = adxl345_write_verify(REG_DATA_FORMAT, FMT_FULLRES_16G)) != ESP_OK) return err;
    if ((err = adxl345_write_verify(REG_POWER_CTL, POWER_MEASURE)) != ESP_OK) return err;
    vTaskDelay(pdMS_TO_TICKS(100));                 // ทิ้งช่วงเริ่มวัด
    if ((err = average(n_avg, off)) != ESP_OK) return err;
    if ((err = adxl345_write_verify(REG_DATA_FORMAT, FMT_FULLRES_16G | FMT_SELF_TEST)) != ESP_OK) return err;
    vTaskDelay(pdMS_TO_TICKS(100));                 // รอแรงทดสอบนิ่ง (⬜ datasheet ระบุจำนวนตัวอย่างที่ต้องทิ้ง)
    err = average(n_avg, on);
    esp_err_t err2 = adxl345_write_verify(REG_DATA_FORMAT, FMT_FULLRES_16G);   // ปิด self-test เสมอ แม้วัดพลาด
    adxl345_standby();
    if (err != ESP_OK) return err;
    if (err2 != ESP_OK) return err2;
    for (int k = 0; k < 3; k++) delta_g[k] = on[k] - off[k];
    return ESP_OK;
}

// ตั้งค่าทั้งชุดตามลำดับ (standby ก่อน · เปิดวัดเป็นขั้นสุดท้าย) · ทุกขั้นตรวจด้วยการอ่านกลับ พลาดขั้นไหนหยุดทันที
esp_err_t adxl345_start_stream(uint8_t rate_code, uint8_t watermark)
{
    esp_err_t err;
    if (watermark < 1 || watermark > 31) return ESP_ERR_INVALID_ARG;   // ช่อง Samples ใน FIFO_CTL มี 5 บิต
    if ((err = adxl345_standby()) != ESP_OK) return err;
    if ((err = adxl345_write_verify(REG_INT_ENABLE, 0x00)) != ESP_OK) return err;
    if ((err = adxl345_write_verify(REG_DATA_FORMAT, FMT_FULLRES_16G)) != ESP_OK) return err;
    if ((err = adxl345_write_verify(REG_BW_RATE, rate_code & 0x0F)) != ESP_OK) return err;
    if ((err = adxl345_write_verify(REG_INT_MAP, 0x00)) != ESP_OK) return err;          // ทุกเหตุการณ์ → INT1
    if ((err = adxl345_write_verify(REG_FIFO_CTL, FIFO_BYPASS)) != ESP_OK) return err;  // bypass = ล้าง FIFO
    if ((err = adxl345_write_verify(REG_FIFO_CTL, FIFO_STREAM | watermark)) != ESP_OK) return err;
    // เปิดแค่ watermark · overrun ไม่ต้องเปิด เพราะบิตใน INT_SOURCE ตั้งอยู่แล้ว (อ่านทุกครั้งที่ drain)
    if ((err = adxl345_write_verify(REG_INT_ENABLE, ADXL345_INT_WATERMARK)) != ESP_OK) return err;
    return adxl345_write_verify(REG_POWER_CTL, POWER_MEASURE);
}

// อ่าน FIFO ให้หมด: INT_SOURCE (บิต overrun) → FIFO_STATUS (มีกี่ช่อง) → อ่านทีละช่อง
int adxl345_drain(adxl345_raw_t *out, int max, uint8_t *int_source, int *entries)
{
    uint8_t src = 0, st = 0;
    if (adxl345_read_reg(REG_INT_SOURCE, &src) != ESP_OK) return -1;
    if (adxl345_read_reg(REG_FIFO_STATUS, &st) != ESP_OK) return -1;
    int n = st & 0x3F;
    if (int_source) *int_source = src;
    if (entries) *entries = n;
    if (n > max) n = max;                      // ไม่อ่านเกินที่ผู้เรียกมีที่เก็บ
    // วนอ่านทีละช่อง · ทุกครั้งที่อ่าน register ข้อมูล FIFO จะเลื่อนช่องถัดไปมาให้เอง
    for (int i = 0; i < n; i++) {
        if (read_xyz(&out[i]) != ESP_OK) return -1;
        // datasheet: ต้องเว้น ≥ 5 µs หลังอ่าน register ข้อมูล ก่อนอ่าน FIFO ช่องถัดไป
        // ไม่งั้น FIFO ยังไม่เลื่อน → ได้ตัวอย่างเดิมซ้ำ (จะโผล่เป็น dup ที่ app_main นับ)
        esp_rom_delay_us(5);
    }
    return n;
}
