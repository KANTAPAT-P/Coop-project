#pragma once
// ค่าตั้งที่ไม่ลับ (ขึ้น git ได้) · ค่าลับอยู่ใน secrets.h (ไม่ขึ้น git)

// ขา I2C ของ MPU6050 บนบอร์ดเขียว — ยังไม่มีผังวงจร
// -1 = ให้เฟิร์มแวร์สแกนหาเอง แล้วพิมพ์ขาที่เจอออก serial → เอามาใส่แทน -1 แล้ว build ใหม่
#define MPU_SDA_PIN   21
#define MPU_SCL_PIN   22
#define MPU_ADDR      0x68      // ถ้าขา AD0 ถูกดึง high จะเป็น 0x69 (สแกนจะบอก)

// หน้าต่างคำนวณ rms · 1024 ตัวอย่าง @ ~1 kHz ≈ 1 s
#define WINDOW_N      1024

// คาบส่งขึ้น ThingsBoard · 🚨 แผน Free 1M data points/เดือน
// 8 key × (86400/30) × 30 วัน ≈ 0.69M ถ้าเปิดทิ้งไว้ทั้งเดือน → อย่าลดคาบโดยไม่คิดโควตา
#define PUBLISH_PERIOD_S  30
