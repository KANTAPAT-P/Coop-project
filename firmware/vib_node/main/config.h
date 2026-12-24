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

// ---- Modbus slave (UART1 → ตัวแปลง TTL-RS485) · docs/modbus-register-map.md · บัสเดียวกับ PZEM (D20)
//   GPIO17 (TX) → TXD/DI ของตัวแปลง · GPIO18 (RX) ← RXD/RO · ⬜ ป้าย TXD/RXD ของโมดูลบางรุ่นต้องต่อตรงไม่ไขว้
//   🚨 ใส่ pull-up 10 kΩ ที่ GPIO17 ภายนอก: ตอน S3 รีเซ็ต/แฟลช ขาลอย ตัวแปลงสลับทิศเองอาจขับบัสค้าง → PZEM เงียบไปด้วย
#define MB_UART           UART_NUM_1
#define PIN_MB_TX         17
#define PIN_MB_RX         18
// ตัวแปลงมีขา DE/RE → ต่อ DE+RE เข้าด้วยกันแล้วไป GPIO16 และตั้งเป็น 16 · ตัวแปลงสลับทิศอัตโนมัติ → -1
// ⬜ รอดูโมดูลที่สั่ง (2026-12-24) ว่าเป็นแบบไหน
#define PIN_MB_DE         (-1)
#define MB_DEFAULT_ID     2                   // PZEM = 1 · ห้ามซ้ำบนบัส
#define MB_DEFAULT_BAUD_CODE 0                // 0 = 9,600 (ตาม PZEM ทั้งบัส) · ค่าที่บันทึกใน NVS มาก่อนค่านี้
#define MB_CORE           0
#define MB_PRIO           10
#define FW_VERSION        0x0001              // 0.1 · ส่งออกที่ input register 2

#define ACQ_CORE          1                   // คอร์ 0 = Modbus
#define ACQ_PRIO          20
#define SUMM_PRIO         5
