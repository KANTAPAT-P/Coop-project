#pragma once
// ชั้นโปรโตคอล Modbus RTU ฝั่ง slave — C ล้วน ไม่ผูกกับ ESP-IDF (ทดสอบบนโน้ตบุ๊กได้)
//
// รับ "หนึ่งเฟรมที่ประกอบแล้ว" (ตัดด้วยช่วงเงียบ 3.5 ตัวอักษร โดยชั้น UART ใน mb_slave.c)
// → ตรวจ CRC / ที่อยู่ slave → ถามค่าจาก backend (regmap.c) → สร้างเฟรมตอบ
//
// รองรับ: FC03 อ่าน holding · FC04 อ่าน input · FC16 เขียน holding หลายตัว (ตามข้อตกลงใน docs/modbus-register-map.md)
// ไม่รองรับ FC06 โดยเจตนา: เขียน float ทีละ register = ครึ่งเก่าครึ่งใหม่ (torn write) → ตอบ exception 01
#include <stddef.h>
#include <stdint.h>

#define MB_FRAME_MAX      256     // เฟรม RTU ยาวสุด (FC04 125 register = 3 + 250 + 2 = 255)
#define MB_READ_MAX       125     // จำนวน register สูงสุดต่อการอ่านหนึ่งครั้ง (ตามสเปก Modbus)
#define MB_WRITE_MAX      123     // จำนวน register สูงสุดต่อ FC16

// รหัส exception ตามสเปก Modbus
#define MB_EX_NONE        0
#define MB_EX_FUNCTION    1       // ไม่รองรับฟังก์ชันนี้
#define MB_EX_ADDRESS     2       // ที่อยู่ register ไม่มี / ข้ามขอบ
#define MB_EX_VALUE       3       // ค่าในคำขอไม่ถูกต้อง (จำนวน · ค่าที่เขียน)

// backend = เจ้าของ register (regmap.c) · คืนรหัส exception (0 = สำเร็จ)
typedef struct {
    uint8_t (*read_input)(void *ctx, uint16_t addr, uint16_t n, uint16_t *out);
    uint8_t (*read_holding)(void *ctx, uint16_t addr, uint16_t n, uint16_t *out);
    uint8_t (*write_holding)(void *ctx, uint16_t addr, uint16_t n, const uint16_t *val);
    void *ctx;
} mb_backend_t;

typedef enum {
    MB_REPLY,           // มีเฟรมตอบใน resp (ปกติหรือ exception) → ส่งกลับ
    MB_IGNORE_OTHER,    // เฟรมถูกต้องแต่ส่งถึง slave อื่น (เช่น PZEM บนบัสเดียวกัน) → เงียบ
    MB_IGNORE_BCAST,    // broadcast (ID 0) → ทำตามแล้วเงียบ (สเปกห้ามตอบ)
    MB_BAD_FRAME,       // สั้นเกิน / CRC ผิด / ความยาวไม่ตรงฟังก์ชัน → เงียบ + นับ error
} mb_result_t;

// CRC-16/MODBUS (poly 0xA001 กลับบิต · เริ่ม 0xFFFF) · ในเฟรมส่งไบต์ต่ำก่อน
uint16_t mb_crc16(const uint8_t *p, size_t n);

// จัดการหนึ่งเฟรม · resp ต้องยาว ≥ MB_FRAME_MAX · *resp_n = ความยาวเฟรมตอบ (เมื่อคืน MB_REPLY)
mb_result_t mb_process(const uint8_t *req, size_t n, uint8_t my_id,
                       const mb_backend_t *be, uint8_t *resp, size_t *resp_n);
