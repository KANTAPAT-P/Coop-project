"""หาว่าขาไหนบน header ของ Maix Dock คือ IO6 (TX ของ ESP8285) ด้วยการ "แอบฟัง"

ใช้:  python -I listen_io6.py <พอร์ต Maix> <พอร์ต CP210x>     เช่น COM5 COM6

ต่อสาย: CP210x RXD → ขาที่สงสัย · GND → GND · **TXD ไม่ต่อ** · 3V3/5V ไม่ต่อ
  (ฟังอย่างเดียว ไม่ส่งอะไรเข้าบอร์ด → ต่อผิดขาก็ไม่เสียหาย)

ทำอะไร: สั่ง MaixPy ปิด-เปิด WIFI_EN เพื่อรีเซ็ต ESP8285 แล้วฟัง CP210x ที่ 115200
  ถ้าเห็น "ets Jan  8 2013" (ข้อความบูตของ ROM ตระกูล ESP) = ต่อถูกขา

ทำไมการทดสอบนี้สำคัญ: CP210x มีนาฬิกาของตัวเอง ไม่เกี่ยวกับ K210
  ถ้า CP210x ได้ขยะแบบเดียวกับที่ K210 ได้ → ต้นเหตุอยู่ที่ฝั่ง 8285 ไม่ใช่ UART ของ K210
  (ผล 2026-12-17: ได้ข้อความบูตเหมือนกันทุกไบต์ → ตัดสมมติฐาน "K210 UART เพี้ยน" ทิ้ง)

อ่านอย่างเดียว ไม่เขียนแฟลชของชิปใดเลย
"""
import sys
import time

import serial

maix_port, ttl_port = sys.argv[1], sys.argv[2]


def open_port(name, baud):
    s = serial.Serial()
    s.port = name
    s.baudrate = baud
    s.timeout = 0.2
    s.dtr = False  # Maix: DTR/RTS ต่อ RST/BOOT ของ K210
    s.rts = False
    s.open()
    return s


def repl(s, line, wait=0.6):
    s.write(line.encode() + b"\r\n")
    time.sleep(wait)
    return s.read(4096).decode("ascii", errors="backslashreplace")


ttl = open_port(ttl_port, 115200)
maix = open_port(maix_port, 115200)

maix.write(b"\x03")          # หยุดโปรแกรมที่รันอยู่ ให้ได้ REPL
time.sleep(0.4)
maix.read(4096)
print(repl(maix, "from fpioa_manager import fm; from Maix import GPIO; from board import board_info; import time"))
print(repl(maix, "fm.register(board_info.WIFI_EN, fm.fpioa.GPIOHS1, force=True); wen = GPIO(GPIO.GPIOHS1, GPIO.OUT); print('en ok')"))

for attempt in range(2):
    ttl.reset_input_buffer()
    repl(maix, "wen.value(0); time.sleep_ms(300); wen.value(1)", wait=0.1)
    buf = b""
    t0 = time.time()
    while time.time() - t0 < 2.0:
        buf += ttl.read(4096)
    print(f"--- รอบ {attempt + 1}: {len(buf)} bytes บน {ttl_port}")
    print(buf[:400].decode("ascii", errors="backslashreplace"))
    print("FOUND_BOOT_TEXT" if b"ets Jan" in buf else "no boot text")

repl(maix, "wen.value(0)")   # ปิด 8285 คืน
maix.close()
ttl.close()
