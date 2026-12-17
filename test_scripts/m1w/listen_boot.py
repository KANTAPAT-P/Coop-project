"""ฟังสาย CP210x เฉยๆ N วินาที ระหว่างที่เราถอด-เสียบไฟบอร์ดเอง แล้วสรุปข้อความบูตของ ESP

ใช้:  python -I listen_boot.py COM6 [วินาที=60]

ใช้ตอนไหน: อยากรู้ว่าชิป ESP (8285 / ESP32) บูตในโหมดไหน
  "boot mode:(3,x)" = บูตปกติจากแฟลช · "(1,x)" = โหมดดาวน์โหลด (GPIO0 ถูกดึงลง)
  ใช้ตรวจตอนลองดึง GPIO0 ลงกราวด์ก่อนแฟลช — ได้ (1,x) แปลว่าดึงถูกจุด

ข้อความบูตของ ROM ส่งที่ 74880 baud บนคริสตัล 26 MHz แต่บนคริสตัล 40 MHz จะออกมาที่
  74880 × 40/26 ≈ 115200 → จึงฟังที่ 115200 ได้ (นี่คือเบาะแสแรกว่า 8285 ใช้คริสตัล 40 MHz)

อ่านอย่างเดียว
"""
import re
import sys
import time

import serial

port = sys.argv[1]
secs = float(sys.argv[2]) if len(sys.argv) > 2 else 60.0

s = serial.Serial()
s.port = port
s.baudrate = 115200
s.timeout = 0.2
s.dtr = False
s.rts = False
s.open()
s.reset_input_buffer()
print(f"ฟัง {port} {secs:.0f} วินาที — ถอด/เสียบไฟบอร์ดได้เลย ...", flush=True)

buf = b""
t0 = time.time()
while time.time() - t0 < secs:
    buf += s.read(4096)
s.close()

print(f"รวม {len(buf)} bytes")
modes = re.findall(rb"boot mode:\((\d),(\d)\)", buf)
print("boot mode ที่เห็น:", [f"({a.decode()},{b.decode()})" for a, b in modes])
for m in re.finditer(rb"ets Jan", buf):
    print("----")
    print(buf[m.start(): m.start() + 300].decode("ascii", errors="backslashreplace"))
if not modes:
    print("ท้ายสุด:", buf[-200:].decode("ascii", errors="backslashreplace"))
