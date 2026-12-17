"""ส่งคำสั่ง MaixPy จากไฟล์ทีละบรรทัดเข้า REPL ของ Maix Dock แล้วพิมพ์คำตอบ

ใช้:  python -I maix_cmds.py COM5 maix-cmds/01_info.txt [รอกี่วินาทีต่อบรรทัด]

ทำไมต้องมีสคริปต์นี้ แทนการพิมพ์ใน terminal เอง
  - คำสั่งชุดเดียวกันรันซ้ำได้ตรงทุกตัวอักษร → เทียบผลก่อน/หลังได้ (เช่นก่อน/หลังใส่เสา)
  - ไฟล์คำสั่งเก็บไว้เป็นหลักฐานว่าทดสอบอะไรไป

กับดักของ REPL ที่ไฟล์คำสั่งต้องเลี่ยง
  - REPL รับทีละบรรทัด → โค้ดหลายบรรทัด (for · def · with) ต้องห่อด้วย
    exec("...\\n...") ให้อยู่บรรทัดเดียว ดูตัวอย่างใน maix-cmds/
  - บรรทัดว่างในไฟล์ถูกข้าม
  - คำสั่งที่ใช้เวลานาน (สแกน WiFi) ต้องเพิ่มเวลารอ ไม่งั้นคำตอบไปโผล่ใต้คำสั่งถัดไป
    (สคริปต์รอต่อให้อีก 0.3 s ทุกครั้งที่ยังมีข้อมูลไหลเข้า)
"""
import sys
import time

import serial

port, cmd_file = sys.argv[1], sys.argv[2]
wait = float(sys.argv[3]) if len(sys.argv) > 3 else 1.5


def drain(ser, secs):
    buf = b""
    end = time.time() + secs
    while time.time() < end:
        chunk = ser.read(ser.in_waiting or 1)
        if chunk:
            buf += chunk
            end = max(end, time.time() + 0.3)   # ยังมีข้อมูลไหล → รอต่อ
    return buf


ser = serial.Serial()
ser.port = port
ser.baudrate = 115200
ser.timeout = 0.1
ser.dtr = False   # DTR/RTS ต่อ RST/BOOT ของ K210 — ต้องต่ำก่อน open()
ser.rts = False
ser.open()

ser.write(b"\r\n")
out = drain(ser, 1)
if b">>>" not in out:
    ser.write(b"\x03\x03\r\n")
    out = drain(ser, 2)
if b">>>" not in out:
    print("ไม่เจอ prompt '>>>':", out.decode("utf-8", errors="replace"))
    sys.exit(1)

with open(cmd_file, encoding="utf-8") as f:
    cmds = [ln.rstrip("\n") for ln in f if ln.strip() and not ln.startswith("#")]

for c in cmds:
    ser.write(c.encode() + b"\r\n")
    print(f"===== {c}")
    print(drain(ser, wait).decode("ascii", errors="backslashreplace"))

ser.close()
