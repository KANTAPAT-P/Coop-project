// ชั้นโปรโตคอล Modbus RTU ฝั่ง slave — ดูข้อตกลงใน modbus_rtu.h
#include "modbus_rtu.h"

// คำนวณ CRC ทีละไบต์ ทีละบิต (ช้ากว่าแบบตาราง แต่เฟรมเรายาวไม่กี่สิบไบต์ที่ 9,600 baud — ไม่มีผล)
uint16_t mb_crc16(const uint8_t *p, size_t n)
{
    uint16_t crc = 0xFFFF;
    // วนทุกไบต์: XOR เข้า CRC แล้วเลื่อนขวา 8 ครั้ง (บิตที่หลุดเป็น 1 → XOR ด้วย polynomial)
    for (size_t i = 0; i < n; i++) {
        crc ^= p[i];
        for (int b = 0; b < 8; b++) {
            crc = (crc & 1) ? (uint16_t)((crc >> 1) ^ 0xA001) : (uint16_t)(crc >> 1);
        }
    }
    return crc;
}

static uint16_t be16(const uint8_t *p)
{
    return (uint16_t)((p[0] << 8) | p[1]);      // Modbus ส่งค่า 16 บิตแบบไบต์สูงก่อน
}

// ต่อ CRC ท้ายเฟรม (ไบต์ต่ำก่อน) · คืนความยาวรวม
static size_t finish(uint8_t *r, size_t n)
{
    uint16_t c = mb_crc16(r, n);
    r[n] = (uint8_t)(c & 0xFF);
    r[n + 1] = (uint8_t)(c >> 8);
    return n + 2;
}

// สร้างเฟรม exception: ID · (FC | 0x80) · รหัส · CRC
static size_t exception(uint8_t *r, uint8_t id, uint8_t fc, uint8_t code)
{
    r[0] = id;
    r[1] = (uint8_t)(fc | 0x80);
    r[2] = code;
    return finish(r, 3);
}

// ขั้นตอน: ตรวจความยาว+CRC → ตรวจ ID → แยกตามฟังก์ชัน (03/04 อ่าน · 16 เขียน) → สร้างคำตอบ
mb_result_t mb_process(const uint8_t *req, size_t n, uint8_t my_id,
                       const mb_backend_t *be, uint8_t *resp, size_t *resp_n)
{
    *resp_n = 0;
    // เฟรมสั้นสุดที่มีความหมาย = ID + FC + CRC 2 ไบต์ · ยาวเกินบัฟเฟอร์ = ขยะ
    if (n < 4 || n > MB_FRAME_MAX) return MB_BAD_FRAME;
    uint16_t crc_rx = (uint16_t)(req[n - 2] | (req[n - 1] << 8));
    if (mb_crc16(req, n - 2) != crc_rx) return MB_BAD_FRAME;     // ไบต์เพี้ยน / สองเฟรมติดกัน

    uint8_t id = req[0], fc = req[1];
    int bcast = (id == 0);
    // ไม่ใช่ของเรา และไม่ใช่ broadcast → เงียบ (บัสเดียวกับ PZEM จะเห็นเฟรมของ ID 1 ตลอด)
    if (!bcast && id != my_id) return MB_IGNORE_OTHER;

    // ---- FC03 / FC04: อ่าน · เฟรมคำขอ = ID FC addr(2) count(2) CRC(2) = 8 ไบต์พอดี
    if (fc == 3 || fc == 4) {
        if (bcast) return MB_BAD_FRAME;          // อ่านแบบ broadcast ไม่มีความหมาย (ไม่มีใครตอบได้)
        if (n != 8) return MB_BAD_FRAME;
        uint16_t addr = be16(&req[2]), cnt = be16(&req[4]);
        if (cnt < 1 || cnt > MB_READ_MAX) {      // จำนวนนอกช่วงที่สเปกอนุญาต
            *resp_n = exception(resp, id, fc, MB_EX_VALUE);
            return MB_REPLY;
        }
        uint16_t regs[MB_READ_MAX];
        uint8_t ex = (fc == 3) ? be->read_holding(be->ctx, addr, cnt, regs)
                               : be->read_input(be->ctx, addr, cnt, regs);
        if (ex) {                                // backend ปฏิเสธ (ที่อยู่ไม่มี ฯลฯ)
            *resp_n = exception(resp, id, fc, ex);
            return MB_REPLY;
        }
        resp[0] = id;
        resp[1] = fc;
        resp[2] = (uint8_t)(cnt * 2);            // จำนวนไบต์ข้อมูล
        // วนเขียนค่าทีละ register แบบไบต์สูงก่อน
        for (uint16_t i = 0; i < cnt; i++) {
            resp[3 + 2 * i] = (uint8_t)(regs[i] >> 8);
            resp[4 + 2 * i] = (uint8_t)(regs[i] & 0xFF);
        }
        *resp_n = finish(resp, 3 + 2 * (size_t)cnt);
        return MB_REPLY;
    }

    // ---- FC16: เขียนหลายตัว · เฟรม = ID FC addr(2) count(2) bytecount(1) ข้อมูล(2×count) CRC(2)
    if (fc == 16) {
        if (n < 9) return MB_BAD_FRAME;
        uint16_t addr = be16(&req[2]), cnt = be16(&req[4]);
        uint8_t bytes = req[6];
        // จำนวนนอกช่วง / bytecount ไม่ตรงกับจำนวน register / ความยาวเฟรมไม่ตรง
        if (cnt < 1 || cnt > MB_WRITE_MAX || bytes != cnt * 2 || n != 9 + (size_t)bytes) {
            if (bcast) return MB_IGNORE_BCAST;
            *resp_n = exception(resp, id, fc, MB_EX_VALUE);
            return MB_REPLY;
        }
        uint16_t val[MB_WRITE_MAX];
        for (uint16_t i = 0; i < cnt; i++) val[i] = be16(&req[7 + 2 * i]);
        uint8_t ex = be->write_holding(be->ctx, addr, cnt, val);
        if (bcast) return MB_IGNORE_BCAST;       // broadcast: ทำแล้ว ห้ามตอบไม่ว่าสำเร็จหรือไม่
        if (ex) {
            *resp_n = exception(resp, id, fc, ex);
            return MB_REPLY;
        }
        // คำตอบของ FC16 = ทวน addr + count ของคำขอ
        for (int i = 0; i < 6; i++) resp[i] = req[i];
        *resp_n = finish(resp, 6);
        return MB_REPLY;
    }

    // ฟังก์ชันอื่น (รวม FC06) → exception 01
    if (bcast) return MB_IGNORE_BCAST;
    *resp_n = exception(resp, id, fc, MB_EX_FUNCTION);
    return MB_REPLY;
}
