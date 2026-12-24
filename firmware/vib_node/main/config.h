#pragma once
// ค่าตั้งของ vib_node · ขาตามผังใน Miro (SPI → ADXL345 ที่ GPIO10–13 · INT1 GPIO4) และ CLAUDE.md หัวข้อ 7
// ⚠️ บนโมดูล N16R8 ห้ามใช้ GPIO35–37 (Octal PSRAM) · 0/3/45/46 = strapping · 19/20 = USB · 43/44 = UART0
//
// การต่อสาย GY-291 → ESP32-S3
//   VCC → 3V3 · GND → GND · CS → GPIO10 · SDA (= SDI/MOSI) → GPIO11 · SCL (= SCLK) → GPIO12
//   SDO (= MISO) → GPIO13 · INT1 → GPIO4 · INT2 ไม่ต่อ
//   สาย SPI สั้น ≤ 20–30 cm (datasheet SPI ≤ 5 MHz)

#define PIN_CS            10
#define PIN_MOSI          11
#define PIN_SCLK          12
#define PIN_MISO          13
#define PIN_INT1          4

// 2 MHz = ขั้นต่ำที่ datasheet แนะนำเมื่อ ODR 3,200 Hz · เผื่อสายจัมเปอร์บน breadboard
// ถ้า DEVID / register อ่านกลับผิดเป็นบางครั้ง → ลดลงก่อน (1 MHz) แล้วค่อยตรวจสาย
#define SPI_CLOCK_HZ      (2 * 1000 * 1000)

#define ODR_CODE          ADXL345_RATE_3200   // ตัดสินใจ 2026-12-14 (design-decisions D2)
#define WINDOW_N          4096                // 1.28 s @ 3,200 Hz (D3) · ต้องตรงกับ window_n ใน modbus-register-map
#define FIFO_WATERMARK    16                  // ปลุกทุก ~5 ms · เหลือ 16 ช่อง = 5 ms ก่อนล้น (แบบเดียวกับ bench_features)
#define WAKE_TIMEOUT_MS   8                   // สั้นกว่า 10 ms ที่ FIFO 32 ช่องเต็ม
#define SELF_TEST_AVG     50                  // ตัวอย่างที่เฉลี่ยต่อสถานะ (100 Hz → 0.5 s)

#define ACQ_CORE          1                   // คอร์ 0 เก็บไว้ให้ Modbus ในขั้นถัดไป
#define ACQ_PRIO          20
#define SUMM_PRIO         5
