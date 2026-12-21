"""อ่าน / เขียนไฟล์ใน /flash ของ M1W (K210) ผ่าน REPL — ยืนยันด้วย CRC32 + ความยาว ทุกครั้ง

ใช้:
  python -I m1w_files.py COM5 ls
  python -I m1w_files.py COM5 get  /flash/main.py  ../../firmware/m1w/factory_backup/main.py
  python -I m1w_files.py COM5 put  ../../firmware/m1w/relay.py  /flash/relay.py
  python -I m1w_files.py COM5 mv   /flash/main.py  /flash/main_factory.py

🚨 ทำไมไม่ใช้ SHA-256: uhashlib.sha256 บน MaixPy v0.5.0 (ตัวเร่ง SHA ของ K210) ผิดเมื่อข้อมูล ≥ 56 ไบต์
  (ถูกเฉพาะ ≤ 55 ไบต์ = หนึ่งบล็อก · ตรวจ 2026-12-21 เทียบ CPython ที่ 55/56/63/64/65/128 ไบต์ + sha256(b'abc'))
  ค่าที่บอร์ดให้ยังคงที่ จึงใช้เทียบบอร์ดกับบอร์ดได้ (hash ใน docs หัวข้อ 4.1) แต่เทียบกับโน้ตบุ๊กไม่ได้
  ubinascii.crc32 เป็นซอฟต์แวร์ล้วน ได้ค่าเท่ากับ zlib.crc32 → ใช้ตัวนี้

ทำไมต้องยืนยัน: เครื่องมือที่แก้ไฟล์ต้องพิสูจน์ว่าแก้สำเร็จ ไม่ใช่เงียบแล้วถือว่าสำเร็จ
  (บทเรียน sed ที่ไม่ match แล้วรายงานว่าผ่าน · CLAUDE.md กฎข้อ 6)
put เขียนลง <ปลายทาง>.tmp ก่อน → เทียบ hash กับไฟล์ในเครื่อง → ตรงแล้วค่อยเปลี่ยนชื่อทับของจริง
  ถ้าสายหลุดกลางทาง ไฟล์จริงยังเป็นของเดิม ไม่ใช่ไฟล์ครึ่งเดียว (main.py ครึ่งเดียว = บอร์ดบูตแล้วพัง)

🚨 ห้ามแตะ /flash/freq.conf (สคริปต์ปฏิเสธเอง) · ⚠️ เขียน /flash ได้รับอนุญาตแล้ว 2026-12-21 แต่สำรองก่อนเสมอ
ส่งทีละบรรทัดแล้วรอ '>>>' ก่อนบรรทัดถัดไป (REPL ของ MaixPy บัฟเฟอร์รับเล็ก ส่งรัวแล้วไบต์หาย)
"""
import re
import zlib
import sys
import time
from pathlib import Path

import serial

sys.path.insert(0, str(Path(__file__).parent))   # -I ไม่ใส่โฟลเดอร์ของสคริปต์ให้
from m1w_run import drain, paste                  # noqa: E402

PROTECTED = ("/flash/freq.conf",)


def board_path(p):
    # 🚨 Git Bash แปลง "/flash/x" เป็น "C:/Program Files/Git/flash/x" ให้เองเงียบๆ (เจอจริง 2026-12-21)
    #    → รันด้วย MSYS_NO_PATHCONV=1 หรือเขียน "flash/x" (ไม่มี / นำหน้า) ก็ได้ สคริปต์เติมให้
    #    ด่านนี้กันไม่ให้ put / mv ไปเขียนผิดที่ ถ้า path ไม่ใช่ใต้ /flash ปฏิเสธเลย
    if p.startswith("flash/"):
        p = "/" + p
    if not p.startswith("/flash/") or ":" in p:
        sys.exit(f"ปฏิเสธ path บนบอร์ด {p!r} — ต้องอยู่ใต้ /flash/ (ถ้ารันจาก Git Bash ใช้ MSYS_NO_PATHCONV=1)")
    return p
CHUNK = 128   # ไบต์ต่อบรรทัด (= 256 ตัวอักษร hex)

HELPER = """
import os, gc, ubinascii, uhashlib
def _rd(p):
    with open(p, 'rb') as f:
        return f.read()
def _crc(p):
    b = _rd(p)
    print('CRC', ubinascii.crc32(b) & 0xffffffff, 'LEN', len(b), 'END' + 'CRC')
def _get(p):
    b = _rd(p)
    for i in range(0, len(b), 96):
        print('HEX', ubinascii.hexlify(b[i:i + 96]).decode())
    print('END' + 'GET')
def _open(p):
    global _f
    try:
        _f.close()      # รอบก่อนล้มกลางทางแล้วทิ้งไฟล์เปิดค้าง (REPL จำตัวแปรข้ามการรัน) → handle รั่ว = ENOENT
    except Exception:
        pass
    gc.collect()
    _f = open(p, 'wb')
def _w(h):
    _f.write(ubinascii.unhexlify(h))
def _close():
    _f.close()
    gc.collect()
def _ls():
    for n in os.listdir('/flash'):
        print('F', n, os.stat('/flash/' + n)[6])
    print('END' + 'LS')
"""


def call(s, expr, until, timeout=10.0):
    s.write(expr.encode() + b"\r\n")
    buf = b""
    end = time.time() + timeout
    while time.time() < end:
        buf += s.read(4096)
        # อ่านต่อจนถึง prompt ด้วย ไม่งั้น '>>>' ค้างในบัฟเฟอร์ไปปนกับคำสั่งถัดไป (เคยทำให้ put ค้าง)
        if until.encode() in buf and buf.rstrip().endswith(b">>>"):
            return buf.decode("utf-8", "replace")
    sys.exit(f"หมดเวลารอ {until!r} หลังคำสั่ง {expr[:60]!r}\n{buf[-300:]!r}")


def wait_prompt(s, timeout=3.0):
    buf = b""
    end = time.time() + timeout
    while time.time() < end:
        buf += s.read(256)
        if buf.rstrip().endswith(b">>>"):
            return buf
    sys.exit(f"ไม่เห็น '>>>' หลังส่งบรรทัด — {buf[-200:]!r}")


def remote_crc(s, path):
    out = call(s, f"_crc({path!r})", "ENDCRC")
    m = re.search(r"CRC (\d+) LEN (\d+)", out)
    if not m:
        sys.exit(f"อ่าน crc ของ {path} ไม่ได้:\n{out}")
    return int(m.group(1)), int(m.group(2))


def cmd_get(s, remote, local):
    out = call(s, f"_get({remote!r})", "ENDGET", timeout=30)
    data = bytes.fromhex("".join(re.findall(r"^HEX ([0-9a-f]+)", out, re.M)))
    crc, n = remote_crc(s, remote)
    got = zlib.crc32(data)
    if got != crc or len(data) != n:
        sys.exit(f"❌ {remote}: ได้ {len(data)} B crc {got:08x} แต่บนบอร์ด {n} B crc {crc:08x}")
    Path(local).parent.mkdir(parents=True, exist_ok=True)
    Path(local).write_bytes(data)
    print(f"✅ get {remote} -> {local}  {n} B  crc32 {crc:08x}")


def cmd_put(s, local, remote):
    if remote in PROTECTED:
        sys.exit(f"ปฏิเสธ: {remote} ห้ามแตะ")
    data = Path(local).read_bytes()
    want = zlib.crc32(data)
    tmp = remote + ".tmp"
    call(s, f"_open({tmp!r}); print('OP'+'EN')", "OPEN")
    for i in range(0, len(data), CHUNK):
        s.write(f"_w('{data[i:i + CHUNK].hex()}')\r\n".encode())
        out = wait_prompt(s)
        if b"Traceback" in out:
            sys.exit(f"เขียนไม่ผ่านที่ไบต์ {i}:\n{out.decode('utf-8', 'replace')}")
    call(s, "_close(); print('CLO'+'SED')", "CLOSED")
    crc, n = remote_crc(s, tmp)
    if crc != want or n != len(data):
        sys.exit(f"❌ {tmp}: บนบอร์ด {n} B crc {crc:08x} ไม่ตรงกับในเครื่อง {len(data)} B crc {want:08x} — ไฟล์จริงไม่ถูกแตะ")
    # os.rename ของ MaixPy ทับไฟล์ที่มีอยู่ไม่ได้ทุกรุ่น → ลบของเก่าก่อน (ตอนนี้ .tmp ยืนยันแล้ว)
    call(s, f"exec(\"try:\\n os.remove({remote!r})\\nexcept OSError:\\n pass\"); os.rename({tmp!r}, {remote!r}); print('REN'+'OK')", "RENOK")
    crc, n = remote_crc(s, remote)
    if crc != want or n != len(data):
        sys.exit(f"❌ หลังเปลี่ยนชื่อ {remote} crc ไม่ตรง")
    print(f"✅ put {local} -> {remote}  {n} B  crc32 {crc:08x}")


def cmd_mv(s, src, dst):
    if src in PROTECTED or dst in PROTECTED:
        sys.exit("ปฏิเสธ: freq.conf ห้ามแตะ")
    crc_before, _ = remote_crc(s, src)
    out = call(s, f"exec(\"try:\\n os.stat({dst!r}); print('EXI'+'STS')\\nexcept OSError:\\n print('FR'+'EE')\")", "\n>>>")
    if "EXISTS" in out:
        sys.exit(f"ปฏิเสธ: {dst} มีอยู่แล้ว (ไม่ทับ)")
    call(s, f"os.rename({src!r}, {dst!r}); print('MV'+'OK')", "MVOK")
    crc_after, n = remote_crc(s, dst)
    if crc_after != crc_before:
        sys.exit("❌ crc เปลี่ยนหลังย้าย")
    print(f"✅ mv {src} -> {dst}  {n} B  crc32 {crc_after:08x}")


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    sys.stdout.reconfigure(errors="backslashreplace")
    port, op, args = sys.argv[1], sys.argv[2], sys.argv[3:]
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = port, 115200, 0.1
    s.dtr = s.rts = False   # Maix: DTR/RTS ต่อ RST/BOOT ของ K210 — ต้องต่ำก่อน open()
    s.open()
    # หยุด main.py ที่อาจรันอยู่ · ลอง Ctrl+C ซ้ำทุก 1 s นานสุด 20 s
    # เพราะเปิดพอร์ตแล้วบอร์ดอาจรีเซ็ต (⬜ สงสัย DTR/RTS) → boot.py กะพริบ 10 s ก่อนถึง main.py
    # เดิมรอ 1 s ครั้งเดียว ยอมแพ้ก่อนบอร์ดพร้อม (เจอ 2026-12-21)
    seen = b""
    for _ in range(20):
        s.write(b"\x03\r\n")
        seen += drain(s, 1.0)
        if b">>>" in seen:
            break
    else:
        tail = seen[-200:].decode("utf-8", "replace")
        sys.exit(f"ไม่เห็น '>>>' บน {port} ใน 20 s · ได้ {len(seen)} ไบต์ · ท้าย: {tail!r}")
    paste(s, HELPER)
    if op == "ls":
        print(call(s, "_ls()", "ENDLS").replace("\r", ""))
    elif op == "crc":
        for p in map(board_path, args):
            crc, n = remote_crc(s, p)
            print(p, n, f"{crc:08x}")
    elif op == "get":
        cmd_get(s, board_path(args[0]), args[1])
    elif op == "put":
        cmd_put(s, args[0], board_path(args[1]))
    elif op == "mv":
        cmd_mv(s, board_path(args[0]), board_path(args[1]))
    else:
        sys.exit(f"ไม่รู้จัก {op}")
    s.close()


if __name__ == "__main__":
    main()
