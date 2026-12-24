// ทดสอบชั้น Modbus ของ vib_node บนโน้ตบุ๊ก (ไม่ต้องมีบอร์ด) — modbus_rtu.c + regmap.c
// build + รัน (จากโฟลเดอร์นี้):
//   clang -std=c11 -Wall -Wextra -I../../firmware/vib_node/main -o <scratch>/mb_selftest.exe modbus_selftest.c
//   <scratch>/mb_selftest.exe
// ค่าอ้างอิงคำนวณแยกด้วย Python (ไม่ได้มาจากโค้ด C ที่ทดสอบ):
//   CRC ของ 01 03 00 00 00 0A = 0xCDC5 (ในเฟรมส่ง C5 CD) · 123.456f = 0x42F6E979 · 25.0f = 0x41C80000
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "../../firmware/vib_node/main/modbus_rtu.c"
#include "../../firmware/vib_node/main/regmap.c"

static int s_fail, s_pass;
#define CHECK(cond, name) do { if (cond) { s_pass++; } else { s_fail++; printf("FAIL %s (line %d)\n", name, __LINE__); } } while (0)

static uint64_t s_now;      // นาฬิกาจำลองที่ backend ใช้

// backend ที่ต่อ modbus_rtu เข้ากับ regmap (แบบเดียวกับใน mb_slave.c)
static uint8_t be_ri(void *c, uint16_t a, uint16_t n, uint16_t *o) { (void)c; return rm_read_input(a, n, o, s_now); }
static uint8_t be_rh(void *c, uint16_t a, uint16_t n, uint16_t *o) { (void)c; return rm_read_holding(a, n, o); }
static uint8_t be_wh(void *c, uint16_t a, uint16_t n, const uint16_t *v) { (void)c; return rm_write_holding(a, n, v, s_now); }
static const mb_backend_t BE = { be_ri, be_rh, be_wh, NULL };

static uint8_t resp[MB_FRAME_MAX];
static size_t resp_n;

// ประกอบเฟรม (ต่อ CRC ให้) แล้วส่งเข้า mb_process
static mb_result_t send(const uint8_t *body, size_t n)
{
    uint8_t f[MB_FRAME_MAX];
    memcpy(f, body, n);
    uint16_t c = mb_crc16(f, n);
    f[n] = c & 0xFF;
    f[n + 1] = c >> 8;
    return mb_process(f, n + 2, 2, &BE, resp, &resp_n);
}

// อ่าน input/holding ผ่านโปรโตคอลจริง · คืน exception (0 = สำเร็จ) และค่าใน out
static int read_regs(uint8_t fc, uint16_t addr, uint16_t cnt, uint16_t *out)
{
    uint8_t b[6] = { 2, fc, addr >> 8, addr & 0xFF, cnt >> 8, cnt & 0xFF };
    if (send(b, 6) != MB_REPLY) return -1;
    if (mb_crc16(resp, resp_n - 2) != (uint16_t)(resp[resp_n - 2] | resp[resp_n - 1] << 8)) return -2;
    if (resp[1] & 0x80) return resp[2];
    for (int i = 0; i < cnt; i++) out[i] = (uint16_t)(resp[3 + 2 * i] << 8 | resp[4 + 2 * i]);
    return 0;
}

static int write_regs(uint8_t id, uint16_t addr, uint16_t cnt, const uint16_t *v, mb_result_t *res)
{
    uint8_t b[MB_FRAME_MAX] = { id, 16, addr >> 8, addr & 0xFF, cnt >> 8, cnt & 0xFF, (uint8_t)(cnt * 2) };
    for (int i = 0; i < cnt; i++) { b[7 + 2 * i] = v[i] >> 8; b[8 + 2 * i] = v[i] & 0xFF; }
    uint8_t f[MB_FRAME_MAX];
    memcpy(f, b, 7 + 2 * cnt);
    uint16_t c = mb_crc16(f, 7 + 2 * cnt);
    f[7 + 2 * cnt] = c & 0xFF;
    f[8 + 2 * cnt] = c >> 8;
    mb_result_t r = mb_process(f, 9 + 2 * cnt, 2, &BE, resp, &resp_n);
    if (res) *res = r;
    if (r != MB_REPLY) return -1;
    return (resp[1] & 0x80) ? resp[2] : 0;
}

static float f32(const uint16_t *r) { uint32_t u = (uint32_t)r[0] << 16 | r[1]; float f; memcpy(&f, &u, 4); return f; }

int main(void)
{
    rm_settings_t st = { 2, 0, 0 };
    rm_init(&st, 0x0001, 4096, 3200, 16);
    uint16_t r[MB_READ_MAX];

    // 1. CRC เทียบค่าจาก Python
    const uint8_t v1[] = { 0x01, 0x03, 0x00, 0x00, 0x00, 0x0A };
    CHECK(mb_crc16(v1, 6) == 0xCDC5, "crc vector");

    // 2. บล็อกระบุตัวตน
    CHECK(read_regs(4, 0, 10, r) == 0, "read identity");
    CHECK(r[0] == 0x4650 && r[1] == 1 && r[3] == 1 && r[4] == 4096 && r[5] == 3200 && r[6] == 16, "identity values");
    CHECK(r[7] == 0x42F6 && r[8] == 0xE979, "test_float ABCD");

    // 3. ก่อนหน้าต่างแรก: ตัวนับ 0 · ค่าวัด NaN มาตรฐาน
    CHECK(read_regs(4, 10, 68, r) == 0, "read measurement 68");
    CHECK(resp_n == 3 + 136 + 2, "response length 68 regs");
    CHECK(r[0] == 0 && r[1] == 0 && r[16 - 10] == 0x7FC0 && r[17 - 10] == 0x0000, "initial NaN");

    // 4. หน้าต่างจริง → หัว = ท้าย · ตำแหน่งตัวชี้วัดตามสูตร 28 + แกน×16 + ลำดับ×2
    rm_window_t w;
    memset(&w, 0, sizeof w);
    w.counter = 0x00010002; w.status = ST_SENSOR_OK | ST_CLIPPED; w.samples = 4096; w.fs = 3200.5f;
    w.rot_used = NAN; w.mean[2] = 1.0f; w.clip = 3;
    for (int a = 0; a < 3; a++) for (int k = 0; k < 8; k++) w.feat[a][k] = (float)(a * 10 + k);
    rm_set_window(&w);
    CHECK(read_regs(4, 10, 68, r) == 0, "read after window");
    CHECK(r[0] == 0x0001 && r[1] == 0x0002 && r[66] == 0x0001 && r[67] == 0x0002, "counter head == tail");
    CHECK(r[14 - 10] == (ST_SENSOR_OK | ST_CLIPPED) && r[26 - 10] == 3, "status + clip");
    CHECK(f32(&r[24 - 10]) == 1.0f, "mean_z");
    CHECK(f32(&r[46 - 10]) == 11.0f, "y.rms at 46");     // แกน Y (1) ลำดับ 1 → 28 + 16 + 2
    CHECK(f32(&r[74 - 10]) == 27.0f, "z.e_mid at 74");   // แกน Z (2) ลำดับ 7 → 28 + 32 + 14
    CHECK(r[18 - 10] == 0x7FC0, "rot_used NaN");

    // 5. เฟรมที่ต้องเงียบ
    uint8_t other[] = { 1, 4, 0, 0, 0, 2 };
    CHECK(send(other, 6) == MB_IGNORE_OTHER, "other slave id ignored");
    uint8_t bad[] = { 2, 4, 0, 0, 0, 2, 0x12, 0x34 };
    CHECK(mb_process(bad, 8, 2, &BE, resp, &resp_n) == MB_BAD_FRAME, "bad crc");
    CHECK(mb_process(bad, 3, 2, &BE, resp, &resp_n) == MB_BAD_FRAME, "too short");
    uint8_t bread[] = { 0, 4, 0, 0, 0, 2 };
    CHECK(send(bread, 6) == MB_BAD_FRAME, "broadcast read rejected");

    // 6. exception
    CHECK(read_regs(4, 90, 10, r) == MB_EX_ADDRESS, "read past end -> 02");
    CHECK(read_regs(4, 0, 0, r) == MB_EX_VALUE, "count 0 -> 03");
    CHECK(read_regs(4, 0, 126, r) == MB_EX_VALUE, "count 126 -> 03");
    CHECK(read_regs(3, 20, 3, r) == MB_EX_ADDRESS, "holding past end -> 02");
    uint8_t fc6[] = { 2, 6, 0, 0, 0x41, 0xC8 };
    CHECK(send(fc6, 6) == MB_REPLY && resp[1] == 0x86 && resp[2] == MB_EX_FUNCTION, "FC06 -> 01");

    // 7. เขียน rot_hint_hz = 25.0 (ครบคู่) → อ่านกลับ · ROT_MISSING ตามอายุ
    bool miss;
    s_now = 1000;
    rm_rot_hint(s_now, &miss);
    CHECK(miss, "rot missing before write");
    uint16_t rot25[] = { 0x41C8, 0x0000 };
    CHECK(write_regs(2, 0, 2, rot25, NULL) == 0, "write rot 25");
    CHECK(resp_n == 8 && resp[5] == 2, "FC16 echo count");
    CHECK(read_regs(3, 0, 2, r) == 0 && r[0] == 0x41C8 && r[1] == 0, "rot read back");
    CHECK(rm_rot_hint(s_now + 29000, &miss) == 25.0f && !miss, "rot fresh at 29 s");
    rm_rot_hint(s_now + 31000, &miss);
    CHECK(miss, "rot stale at 31 s");
    s_now = 3000;
    CHECK(read_regs(4, 92, 2, r) == 0 && ((uint32_t)r[0] << 16 | r[1]) == 2000, "rot age 2000 ms");

    // 8. torn write / ค่าผิด → ปฏิเสธ และค่าเดิมไม่เปลี่ยน
    uint16_t half[] = { 0x4248 };
    CHECK(write_regs(2, 1, 1, half, NULL) == MB_EX_VALUE, "half float -> 03");
    uint16_t nan[] = { 0x7FC0, 0x0000 }, big[] = { 0x4396, 0x0000 };   // 300.0f
    CHECK(write_regs(2, 0, 2, nan, NULL) == MB_EX_VALUE, "rot NaN -> 03");
    CHECK(write_regs(2, 0, 2, big, NULL) == MB_EX_VALUE, "rot 300 -> 03");
    CHECK(read_regs(3, 0, 2, r) == 0 && r[0] == 0x41C8, "rot unchanged after rejects");
    uint16_t z[] = { 0 };
    CHECK(write_regs(2, 5, 1, z, NULL) == MB_EX_ADDRESS, "reserved -> 02");
    uint16_t id0[] = { 0 };
    CHECK(write_regs(2, HR_SLAVE_ID, 1, id0, NULL) == MB_EX_VALUE, "slave_id 0 -> 03");

    // 9. bytecount ไม่ตรง
    uint8_t bc[] = { 2, 16, 0, 0, 0, 2, 3, 0x41, 0xC8, 0x00 };
    CHECK(send(bc, 10) == MB_REPLY && resp[2] == MB_EX_VALUE, "bytecount mismatch -> 03");

    // 10. command 1 ต้อง unlock · unlock หมดอายุ 10 s · กุญแจใช้ครั้งเดียว
    rm_settings_t got;
    uint16_t c1[] = { 1 }, key[] = { RM_UNLOCK_KEY }, id5[] = { 5 };
    CHECK(write_regs(2, HR_COMMAND, 1, c1, NULL) == MB_EX_VALUE, "save without unlock -> 03");
    CHECK(rm_take_action(&got) == RM_ACT_NONE, "no action after reject");
    CHECK(write_regs(2, HR_SLAVE_ID, 1, id5, NULL) == 0, "stage slave_id 5");
    s_now = 10000;
    CHECK(write_regs(2, HR_UNLOCK, 1, key, NULL) == 0, "unlock");
    s_now = 21000;
    CHECK(write_regs(2, HR_COMMAND, 1, c1, NULL) == MB_EX_VALUE, "unlock expired at 11 s -> 03");
    CHECK(write_regs(2, HR_UNLOCK, 1, key, NULL) == 0, "unlock again");
    s_now = 25000;
    CHECK(write_regs(2, HR_COMMAND, 1, c1, NULL) == 0, "save within 4 s");
    CHECK(rm_take_action(&got) == RM_ACT_SAVE_REBOOT && got.slave_id == 5, "save action + staged id");
    CHECK(rm_take_action(&got) == RM_ACT_NONE, "action consumed");
    CHECK(write_regs(2, HR_COMMAND, 1, c1, NULL) == MB_EX_VALUE, "key single use");
    uint16_t both[] = { RM_UNLOCK_KEY, 1 };
    CHECK(write_regs(2, HR_UNLOCK, 2, both, NULL) == 0 && rm_take_action(&got) == RM_ACT_SAVE_REBOOT, "unlock+save same request");
    CHECK(read_regs(3, HR_UNLOCK, 2, r) == 0 && r[0] == 0 && r[1] == 0, "unlock/command read 0");

    // 11. broadcast เขียนได้แต่ไม่ตอบ
    uint16_t rot30[] = { 0x41F0, 0x0000 };
    mb_result_t res;
    write_regs(0, 0, 2, rot30, &res);
    CHECK(res == MB_IGNORE_BCAST, "broadcast no reply");
    CHECK(rm_rot_hint(s_now, &miss) == 30.0f, "broadcast applied");

    // 12. command 3 ล้างตัวนับ (หักฐาน) · compute_max ล้างด้วย
    rm_set_diag(5, 2, 17000, 3, 1, 300);
    CHECK(read_regs(4, 80, 2, r) == 0 && r[1] == 5, "ovr total 5");
    uint16_t c3[] = { 3 };
    CHECK(write_regs(2, HR_COMMAND, 1, c3, NULL) == 0, "clear diag");
    CHECK(read_regs(4, 80, 10, r) == 0 && r[1] == 0 && r[3] == 0 && r[9] == 0, "counters + max cleared");
    rm_set_diag(7, 2, 12000, 3, 1, 300);
    CHECK(read_regs(4, 80, 10, r) == 0 && r[1] == 2 && r[8] == 0 && r[9] == 12000, "ovr 2 after clear · max 12000");

    // 13. tol_hz แคบกว่าหนึ่งช่อง → ขยาย + บอก
    bool cl;
    uint16_t tol05[] = { 0x3F00, 0x0000 };      // 0.5f
    CHECK(write_regs(2, HR_TOL, 2, tol05, NULL) == 0, "write tol 0.5");
    CHECK(rm_tol_hz(0.78125f, &cl) == 0.78125f && cl, "tol clamped");

    printf("%d/%d passed\n", s_pass, s_pass + s_fail);
    return s_fail ? 1 : 0;
}
