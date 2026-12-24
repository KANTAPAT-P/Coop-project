"""โน้ตบุ๊กเป็น Modbus master ถาม vib_node (ESP32-S3) ทาง RS485 — ใช้ทดสอบ slave ก่อนมี master บน M1W

ต่อสาย: โน้ตบุ๊ก → CP210x (USB-TTL) → ตัวแปลง TTL-RS485 ─A/B/GND─ ตัวแปลง TTL-RS485 → GPIO17/18 ของ S3
        (หรือสาย USB-RS485 ถ้ามี) · ⚠️ ไม่ต่อขา 3V3/5V ของ CP210x · ⚠️ ตัวแปลงฝั่งโน้ตบุ๊กต้องสลับทิศเอง
        (CP210x ไม่มีขา DE ให้) ถ้าเป็นแบบมีขา DE/RE ต้องใช้ตัวที่สลับทิศอัตโนมัติฝั่งนี้

ขั้นตอน (ตาม docs/modbus-register-map.md หัวข้อ 6)
  1. อ่านบล็อก ก (input 0–9) → ตรวจ magic · map_version · test_float = 123.456 (ตรวจลำดับไบต์)
  2. (ถ้าใส่ --rot) เขียน rot_hint_hz ด้วย FC16 สอง register ในคำขอเดียว
  3. วนอ่านบล็อกการวัด (input 10–77 · 68 register ในคำขอเดียว) ทุก ~1 s
     → ตรวจหัว = ท้าย · ตัวซ้ำ · ตัวนับกระโดด · ถอดบิตสถานะ · พิมพ์ rms / p2p / mean
  4. อ่านบล็อกวินิจฉัย (input 80–95) แล้วพิมพ์สรุป

ใช้ Python ของ ESP-IDF (มี pyserial):
  & $py -I mb_master_probe.py COM6 --id 2 --baud 9600 --n 20 --rot 25
  & $py -I mb_master_probe.py --selftest      # ตรวจ CRC/ถอด float กับค่าที่รู้คำตอบ ไม่ต้องต่ออะไร
"""
import argparse
import math
import struct
import sys
import time

STATUS_BITS = ["SENSOR_OK", "FIFO_OVERRUN", "SHORT_WINDOW", "ROT_MISSING",
               "CLIPPED", "WARMUP", "RAW_STREAMING", "TOL_CLAMPED"]
FEATS = ["p2p", "rms", "kurt", "crest", "h1_frac", "r21", "e_low", "e_mid"]


# CRC16 ของ Modbus (poly 0xA001 · เริ่ม 0xFFFF) · ส่งไบต์ต่ำก่อน
def crc16(data: bytes) -> int:
    crc = 0xFFFF
    # วนทุกไบต์ → XOR เข้า → เลื่อน 8 บิต (บิตที่หลุดเป็น 1 ให้ XOR poly)
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


# ต่อ CRC ท้ายเฟรม
def with_crc(pdu: bytes) -> bytes:
    c = crc16(pdu)
    return pdu + bytes([c & 0xFF, c >> 8])


# สองคำ (ABCD = คำสูงก่อน) → uint32 / float32
def u32(r, i):
    return (r[i] << 16) | r[i + 1]


def f32(r, i):
    return struct.unpack(">f", struct.pack(">HH", r[i], r[i + 1]))[0]


class ModbusError(Exception):
    pass


# ส่งคำขอหนึ่งครั้ง → รอคำตอบตามความยาวที่คาด → ตรวจ CRC / ID / exception
def transact(ser, req: bytes, expect_len: int):
    ser.reset_input_buffer()                 # ทิ้งไบต์ค้าง (เช่นคำตอบเก่าของ PZEM บนบัสเดียวกัน)
    ser.write(req)
    ser.flush()
    resp = ser.read(expect_len)
    # ไม่ได้อะไรเลย = slave ไม่ตอบ (ID / baud / A-B สลับ / สายขาด / ตัวแปลงไม่สลับทิศ)
    if not resp:
        raise ModbusError("timeout (ไม่มีคำตอบ)")
    # ถ้าบิตสูงของ function code ตั้ง = exception (ยาว 5 ไบต์)
    if len(resp) >= 2 and resp[1] & 0x80:
        if len(resp) >= 5 and crc16(resp[:5]) == 0:
            raise ModbusError(f"exception code {resp[2]:02X}")
        raise ModbusError(f"exception เฟรมเสีย {resp.hex(' ')}")
    if len(resp) < expect_len:
        raise ModbusError(f"คำตอบสั้น {len(resp)}/{expect_len} ไบต์ · {resp.hex(' ')}")
    if crc16(resp) != 0:                     # CRC ของทั้งเฟรมรวม CRC ต้องได้ 0
        raise ModbusError(f"CRC ผิด {resp.hex(' ')}")
    if resp[0] != req[0]:
        raise ModbusError(f"ID ผิด ได้ {resp[0]} คาด {req[0]}")
    return resp


# FC03/FC04 อ่าน n register → list ของ uint16
def read_regs(ser, sid, fc, addr, n):
    req = with_crc(struct.pack(">BBHH", sid, fc, addr, n))
    resp = transact(ser, req, 5 + 2 * n)
    if resp[2] != 2 * n:
        raise ModbusError(f"byte count {resp[2]} ≠ {2 * n}")
    return list(struct.unpack(f">{n}H", resp[3:3 + 2 * n]))


# FC16 เขียนหลาย register ในคำขอเดียว (float ต้องเขียนสองคำพร้อมกันเสมอ กัน torn write)
def write_regs(ser, sid, addr, vals):
    n = len(vals)
    req = with_crc(struct.pack(f">BBHHB{n}H", sid, 16, addr, n, 2 * n, *vals))
    transact(ser, req, 8)


def float_words(x):
    return list(struct.unpack(">HH", struct.pack(">f", x)))


# บล็อก ก: ตรวจว่าคุยกับอุปกรณ์ถูกตัวและลำดับไบต์ตรง → คืน True ถ้าผ่าน
def check_identity(ser, sid):
    r = read_regs(ser, sid, 4, 0, 10)
    tf = f32(r, 7)
    ok = r[0] == 0x4650 and r[1] == 1 and abs(tf - 123.456) < 1e-3
    print(f"magic=0x{r[0]:04X} map={r[1]} fw=0x{r[2]:04X} feature_def={r[3]} window_n={r[4]} "
          f"odr={r[5]} range=±{r[6]} g test_float={tf!r} → {'✅' if ok else '❌'}")
    # test_float ผิดแต่ magic ถูก = ลำดับคำ/ไบต์ของ float ไม่ตรงกัน (ห้ามแก้ที่อยู่พร้อมกัน)
    if r[0] == 0x4650 and abs(tf - 123.456) >= 1e-3:
        print("   ⚠️ magic ถูกแต่ test_float ผิด → ลำดับไบต์ของ float ไม่ตรง")
    return ok


# ถอดบิตสถานะเป็นชื่อ
def status_names(st):
    return "|".join(name for i, name in enumerate(STATUS_BITS) if st >> i & 1) or "-"


# วนอ่านบล็อกการวัด n รอบ · นับตัวซ้ำ / หาย / ฉีก / timeout
def poll(ser, sid, n, period):
    last = None
    stats = {"ok": 0, "dup": 0, "gap": 0, "torn": 0, "err": 0}
    for _ in range(n):
        t0 = time.monotonic()
        try:
            r = read_regs(ser, sid, 4, 10, 68)
        except ModbusError as e:
            stats["err"] += 1
            print(f"   ❌ {e}")
        else:
            head, tail = u32(r, 0), u32(r, 66)
            # หัว ≠ ท้าย = อ่านฉีก (ไม่ควรเกิดเพราะ slave ล็อกทั้งบล็อก)
            if head != tail:
                stats["torn"] += 1
                print(f"   ❌ ฉีก head={head} tail={tail}")
            # ตัวนับเท่าเดิม = หน้าต่างเดิม (อ่านถี่กว่า 1.28 s) → ทิ้ง ไม่นับซ้ำ
            elif head == last:
                stats["dup"] += 1
            else:
                # ตัวนับกระโดดเกิน 1 = มีหน้าต่างที่ไม่ได้อ่าน · ลดลง = S3 รีบูต
                if last is not None and head != last + 1:
                    stats["gap"] += 1
                    print(f"   ⚠️ ตัวนับ {last} → {head}" + (" (รีบูต?)" if head < last else ""))
                last = head
                stats["ok"] += 1
                st = r[4]
                rms = [f32(r, 18 + a * 16 + 2) for a in range(3)]
                p2p = [f32(r, 18 + a * 16) for a in range(3)]
                mean = [f32(r, 10 + a * 2) for a in range(3)]
                nan_feats = sum(math.isnan(f32(r, 18 + a * 16 + k * 2)) for a in range(3) for k in range(8))
                print(f"wc={head} end={u32(r, 2)}ms st={status_names(st)} n={r[5]} fs={f32(r, 6):.1f} "
                      f"rot={f32(r, 8):.2f} mean=({mean[0]:+.3f} {mean[1]:+.3f} {mean[2]:+.3f}) clip={r[16]} "
                      f"rms_mg=({rms[0]*1e3:.2f} {rms[1]*1e3:.2f} {rms[2]*1e3:.2f}) "
                      f"p2p_mg=({p2p[0]*1e3:.0f} {p2p[1]*1e3:.0f} {p2p[2]*1e3:.0f}) NaN={nan_feats}/24")
        time.sleep(max(0.0, period - (time.monotonic() - t0)))
    return stats


# บล็อกวินิจฉัย 80–95
def diag(ser, sid):
    r = read_regs(ser, sid, 4, 80, 16)
    age = u32(r, 12)
    print(f"diag: fifo_ovr={u32(r, 0)} rx_err={u32(r, 2)} uptime={u32(r, 4)}s "
          f"compute_last={u32(r, 6)}us compute_max={u32(r, 8)}us boots={r[10]} reset_reason={r[11]} "
          f"rot_age={'ไม่เคยได้' if age == 0xFFFFFFFF else f'{age}ms'} heap={r[14]}kB")


# ตรวจตัวเองกับค่าที่คำนวณแยกไว้แล้ว (ค่าเดียวกับ modbus_selftest.c)
def selftest():
    checks = [
        ("CRC 01 03 00 00 00 0A = 0xCDC5", crc16(bytes.fromhex("01030000000A")) == 0xCDC5),
        ("ต่อ CRC แล้ว CRC ทั้งเฟรม = 0", crc16(with_crc(bytes.fromhex("0204000A0044"))) == 0),
        ("123.456 → 0x42F6 0xE979", float_words(123.456) == [0x42F6, 0xE979]),
        ("ถอดกลับ 123.456", abs(f32([0x42F6, 0xE979], 0) - 123.456) < 1e-4),
        ("u32 คำสูงก่อน", u32([0x0001, 0x0002], 0) == 0x00010002),
        ("NaN 0x7FC00000", math.isnan(f32([0x7FC0, 0x0000], 0))),
    ]
    for name, ok in checks:
        print(("✅ " if ok else "❌ ") + name)
    return all(ok for _, ok in checks)


def main():
    # คอนโซล Windows ภาษาไทยเป็น cp874 → พิมพ์ ✅ ± แล้วล้ม · บังคับ utf-8 ที่นี่ ไม่ต้องจำตั้ง PYTHONIOENCODING
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("port", nargs="?")
    ap.add_argument("--id", type=int, default=2)
    ap.add_argument("--baud", type=int, default=9600)
    ap.add_argument("--n", type=int, default=20, help="จำนวนรอบอ่านบล็อกการวัด")
    ap.add_argument("--period", type=float, default=1.0)
    ap.add_argument("--rot", type=float, help="เขียน rot_hint_hz ก่อนเริ่มอ่าน (0 = ไม่รู้)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()

    if a.selftest:
        sys.exit(0 if selftest() else 1)
    if not a.port:
        ap.error("ต้องระบุพอร์ต เช่น COM6")

    import serial  # นำเข้าตรงนี้ → --selftest รันได้แม้ไม่มี pyserial
    with serial.Serial(a.port, a.baud, bytesize=8, parity="N", stopbits=1, timeout=0.5) as ser:
        ser.dtr = False
        ser.rts = False
        if not check_identity(ser, a.id):
            sys.exit(1)
        if a.rot is not None:
            write_regs(ser, a.id, 0, float_words(a.rot))
            print(f"เขียน rot_hint_hz = {a.rot} แล้ว")
        st = poll(ser, a.id, a.n, a.period)
        diag(ser, a.id)
        print(f"สรุป: หน้าต่างใหม่ {st['ok']} · ซ้ำ {st['dup']} · ตัวนับกระโดด {st['gap']} · "
              f"ฉีก {st['torn']} · คำขอพลาด {st['err']} จาก {a.n} รอบ")


if __name__ == "__main__":
    main()
