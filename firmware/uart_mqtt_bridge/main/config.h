#pragma once
// ค่าตั้งของตัวส่งต่อ · ขาอ้างอิง docs/poc-integration-plan.md หัวข้อ 4.3

// ลิงก์กับ M1W (หรือสาย USB-TTL ตอนทดสอบ E1) · ข้ามสาย: TX ของฝั่งหนึ่ง → RX ของอีกฝั่ง
// GPIO16/17 ปลอดภัยบน ESP32-WROOM-32 (ไม่ใช่ strapping · ไม่ใช่ UART0/USB)
// ⚠️ ถ้าโมดูลเป็น WROVER ขา 16/17 ต่อ PSRAM อยู่ → ต้องย้ายขา
#define LINK_UART_NUM   UART_NUM_2
#define LINK_RX_PIN     16      // ← TX ของ M1W (IO9)
#define LINK_TX_PIN     17      // → RX ของ M1W (IO10)
#define LINK_BAUD       115200

// หนึ่งบรรทัด = JSON object หนึ่งก้อน ปิดท้ายด้วย '\n'
#define LINK_LINE_MAX            768     // ยาวกว่านี้ = ทิ้งทั้งบรรทัด (ERR long)
#define LINK_LINE_GAP_MS         500     // ไบต์ค้างครึ่งบรรทัดนานกว่านี้ = ทิ้ง (อีกฝั่งรีเซ็ตกลางบรรทัด)

// ส่งเวลาจริงให้ M1W (ไม่มี RTC) เป็นบรรทัด "TIME <epoch_ms>" ทุกกี่วินาที · 0 = ไม่ส่งเอง
#define TIME_PUSH_PERIOD_S  60

// สถานะของตัวส่งต่อเองขึ้น ThingsBoard ทุกกี่วินาที (กินโควตา 1M data points/เดือน → อย่าถี่)
// 7 คีย์ × 288 ครั้ง/วัน × 30 ≈ 60k/เดือน
#define STATUS_PERIOD_S     300
