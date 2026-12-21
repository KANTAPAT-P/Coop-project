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

// ส่งทางไหน (W1 · docs/poc-integration-plan.md)
//   0 = MQTT ตรงเข้า ThingsBoard (ขั้น 1 เดิม)
//   1 = ESP-NOW ไปหา ESP32 bridge · ยังต่อ WiFi อยู่ (ให้อยู่ช่องเดียวกับ bridge + ได้ NTP) แต่ไม่เปิด MQTT
//       ห้ามเปิดทั้งสองทาง: token เดียวกัน = ข้อมูลซ้ำปนกันบน ThingsBoard + กินโควตาสองเท่า
#define SEND_VIA_ESPNOW   1

// MAC ของ ESP32 bridge (ดูได้จาก log ตอนบูตของ bridge: "this board MAC ..." หรือจาก esptool ตอนแฟลช)
// FF:FF:FF:FF:FF:FF = broadcast ใช้ค้นหาตอนยังไม่รู้ MAC เท่านั้น (ไม่มี ACK)
// MAC ไม่ใช่ความลับ (ทุกเฟรม WiFi ประกาศออกอากาศอยู่แล้ว) จึงเก็บที่นี่ได้ · เปลี่ยนบอร์ด bridge = ต้องแก้ตรงนี้
#define BRIDGE_MAC  {0x80, 0xF3, 0xDA, 0x4C, 0x43, 0x44}   // ESP32 DevKit bridge (อ่านจาก esptool 2026-12-21)
