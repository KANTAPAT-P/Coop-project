"""ตรวจ Maix Dock (K210) แบบอ่านอย่างเดียว — ใช้เป็นขั้นแรกเสมอหลังเสียบสาย

ใช้:  python -I maix_probe.py COM5

ทำอะไร
  1. เปิดพอร์ตโดยกด DTR/RTS ไว้ต่ำ (บน Maix Dock สองขานี้ต่อ RST/BOOT ของ K210
     ถ้าปล่อยให้ pyserial ยกขึ้นตามค่าเริ่มต้น บอร์ดอาจรีเซ็ตหรือเข้าโหมดแฟลช)
  2. ฟังเฉยๆ 3 วินาที แล้วกด Enter หา prompt '>>>' ของ MicroPython
  3. ถ้าไม่เจอ ส่ง Ctrl+C (หยุด main.py ที่รันอยู่ · ไม่แตะไฟล์ใน /flash)
  4. เจอ REPL แล้ว ถามเวอร์ชัน · รายการไฟล์ · หน่วยความจำ

ไม่แฟลช ไม่ลบ ไม่เขียนไฟล์ใดๆ
🚨 พอร์ต CH340 (VID 1A86:7523) ใช้ทั้ง Maix Dock และ ESP32 DevKit ตัวใหม่
   ถ้าผลออกมาเป็น log ของ ESP32 แทน '>>>' แปลว่าเสียบผิดตัว
"""
import sys
import time

import serial

port = sys.argv[1] if len(sys.argv) > 1 else "COM5"


def drain(ser, secs):
    """อ่านทุกอย่างที่เข้ามาภายใน secs วินาที"""
    buf = b""
    end = time.time() + secs
    while time.time() < end:
        chunk = ser.read(ser.in_waiting or 1)
        if chunk:
            buf += chunk
    return buf


def show(label, data):
    print(f"----- {label} ({len(data)} bytes) -----")
    print(data.decode("utf-8", errors="replace"))


ser = serial.Serial()
ser.port = port
ser.baudrate = 115200
ser.timeout = 0.1
ser.dtr = False   # ต้องตั้งก่อน open() — ตั้งหลัง open ขาจะกระตุกไปแล้วหนึ่งครั้ง
ser.rts = False
ser.open()

show("ฟังเฉยๆ 3 s", drain(ser, 3))

ser.write(b"\r\n")
out = drain(ser, 2)
show("หลังกด Enter", out)

if b">>>" not in out:
    ser.write(b"\x03\x03")
    out = drain(ser, 2)
    ser.write(b"\r\n")
    out += drain(ser, 2)
    show("หลัง Ctrl+C", out)

if b">>>" in out:
    cmds = [
        "import sys; print(sys.implementation); print(sys.version)",
        "import os; print(os.uname())",
        "print(os.listdir('/flash'))",
        "import gc; gc.collect(); print('mem_free', gc.mem_free())",
    ]
    for c in cmds:
        ser.write(c.encode() + b"\r\n")
        show(c, drain(ser, 1.5))
else:
    print("ไม่เจอ prompt '>>>' — เช็คว่าเป็นพอร์ตของ Maix จริงไหม")

ser.close()
