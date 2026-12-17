"""E2: ทดสอบ UART1 ของ M1W — IO9 ส่ง (TX) · IO10 รับ (RX) — โดยมีโน้ตบุ๊กเป็นอีกฝั่ง

ใช้:  python -I e2_m1w_uart.py <พอร์ต Maix> <พอร์ต CP210x> [--rx]     เช่น COM5 COM6

ต่อสาย
  ส่วนที่ 1 (ไม่ใส่ --rx):  CP210x RXD → IO9 · GND → GND · TXD ยังไม่ต่อ
  ส่วนที่ 2 (--rx):          เพิ่ม CP210x TXD → IO10
     ต่อ TXD *หลัง* รันส่วนที่ 1 แล้ว เพราะตอนนั้น IO10 ถูกตั้งเป็นขารับแล้ว
     ถ้าต่อก่อน ขาอาจยังเป็นขาออกอยู่ → สองฝั่งขับสายชนกัน
  ห้ามต่อขา 3V3/5V ของ CP210x (บอร์ดมีไฟจาก USB ของตัวเองแล้ว)

ทำไมแยกเป็น E2 ก่อนต่อเข้า ESP32 (E3)
  ถ้าต่อ M1W → ESP32 ตรงแล้วไม่มีอะไรขึ้น ThingsBoard จะแยกไม่ออกว่าพังที่ M1W ที่สาย
  หรือที่ ESP32 · E1 พิสูจน์ฝั่ง ESP32 ไปแล้ว · E2 พิสูจน์ฝั่ง M1W · E3 จึงเหลือแค่สาย

ระหว่างทดสอบ: ปิด ESP8285 ไว้ (WIFI_EN = 0) · ไม่เขียนอะไรลง /flash
ผล 2026-12-17: TX_OK (ได้ {"m1w_seq":1..5} ครบ 5 บรรทัด) · RX_OK (M1W ได้ "PONG from laptop" ครบ)
"""
import sys
import time

import serial

maix_port, ttl_port = sys.argv[1], sys.argv[2]
do_rx = "--rx" in sys.argv


def open_port(name):
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = name, 115200, 0.2
    s.dtr = s.rts = False   # Maix: DTR/RTS ต่อ RST/BOOT ของ K210
    s.open()
    return s


def repl(s, line, wait=0.5):
    s.write(line.encode() + b"\r\n")
    time.sleep(wait)
    return s.read(8192).decode("ascii", "backslashreplace")


ttl = open_port(ttl_port)
maix = open_port(maix_port)
maix.write(b"\x03")
time.sleep(0.4)
first = maix.read(8192)
if b">>>" not in first and b">>>" not in maix.read(8192):
    # ไม่เจอ prompt อาจเป็นเพราะเสียบ ESP32 (CH340 เหมือนกัน) แทน Maix — ลองต่ออีกครั้งเดียว
    print("เตือน: ยังไม่เห็น '>>>' — ถ้าข้างล่างไม่ใช่คำตอบของ MaixPy ให้หยุดแล้วเช็คพอร์ต")

setup = [
    "from fpioa_manager import fm; from machine import UART; from Maix import GPIO; from board import board_info; import time",
    # ปิด ESP8285 — กันมันส่งขยะ และกันใครเผลอต่อสายเข้า IO6/IO7
    "fm.register(board_info.WIFI_EN, fm.fpioa.GPIOHS1, force=True); GPIO(GPIO.GPIOHS1, GPIO.OUT).value(0)",
    # FPIOA ของ K210: ฟังก์ชัน UART1 ไปลงขาไหนก็ได้ — ที่นี่เลือก IO9/IO10
    "fm.register(9, fm.fpioa.UART1_TX, force=True); fm.register(10, fm.fpioa.UART1_RX, force=True)",
    "l = UART(UART.UART1, 115200, timeout=200, read_buf_len=2048); print('uart1 ok')",
]
for c in setup:
    print(repl(maix, c).strip().splitlines()[-2:])

# ---- ส่วนที่ 1: M1W ส่ง 5 บรรทัด โน้ตบุ๊กฟัง ----
ttl.reset_input_buffer()
# loop หลายบรรทัดต้องห่อด้วย exec() เพราะ REPL รับทีละบรรทัด
repl(maix, "exec(\"for i in range(1,6):\\n l.write('{\\\"m1w_seq\\\":%d}\\\\n' % i)\\n time.sleep_ms(200)\\n\")", wait=1.6)
time.sleep(0.3)
got = ttl.read(4096)
lines = [x for x in got.split(b"\n") if x.strip()]
print(f"TX test: CP210x ได้ {len(got)} bytes, {len(lines)} บรรทัด")
for x in lines:
    print("   ", x.decode("ascii", "backslashreplace"))
print("TX_OK" if len(lines) == 5 and all(x.startswith(b'{"m1w_seq":') for x in lines) else "TX_FAIL")

# ---- ส่วนที่ 2: โน้ตบุ๊กส่ง M1W รับ ----
if do_rx:
    repl(maix, "l.read()")                 # ล้างของค้างในบัฟเฟอร์ก่อน
    ttl.write(b"PONG from laptop\n")
    time.sleep(0.3)
    out = repl(maix, "print('m1w got', l.read())")
    print("RX test:", out.strip().splitlines()[-2:])
    print("RX_OK" if "PONG from laptop" in out else "RX_FAIL")

maix.close()
ttl.close()
