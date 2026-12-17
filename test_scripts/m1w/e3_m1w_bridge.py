"""E3 (= M2): M1W ส่ง JSON ผ่านสาย UART เข้า ESP32 bridge → WiFi → ThingsBoard

ใช้:  python -I e3_m1w_bridge.py <พอร์ต Maix> [--count 5] [--start 101]

ต่อสาย (ไขว้):  M1W IO9 (TX) → ESP32 GPIO16 (RX2) · M1W IO10 (RX) ← ESP32 GPIO17 (TX2) · GND — GND
               ห้ามต่อไฟ 3V3/5V ระหว่างบอร์ด (ต่างตัวต่างได้ไฟจาก USB ของตัวเอง)
               ESP32 ต้องรันเฟิร์มแวร์ firmware/uart_mqtt_bridge และต่อ WiFi ได้แล้ว

ต่างจาก E1 ตรงไหน: E1 โน้ตบุ๊กแกล้งเป็น M1W · ที่นี่ **โค้ดบน M1W เป็นคนส่งเอง**
  โน้ตบุ๊กแค่พิมพ์โค้ดเข้า REPL แล้วอ่านผลที่ M1W พิมพ์ออกมา — โน้ตบุ๊กไม่ได้แตะสาย M1W↔ESP32 เลย

ขั้นตอนบน M1W: ปิด ESP8285 · ตั้ง UART1 บน IO9/IO10 · PING (ต้องได้ PONG) · TIME? (ต้องได้ TIME <ms>)
  · ส่ง {"m1w_seq":N,...} ทีละบรรทัด นับ OK / ERR ที่ ESP32 ตอบ

ผ่าน = OK ครบทุกบรรทัด และบน ThingsBoard m1w_seq ขึ้นไปถึงเลขสุดท้าย
  (OK แปลว่าเข้าคิว MQTT แล้ว ยังไม่ใช่ broker ตอบรับ → ต้องดู dashboard ด้วย)
ถ้าได้ ERR offline = สายถูก แต่ ESP32 ยังไม่ได้เน็ต
ถ้าไม่ได้อะไรกลับเลย = สาย TX/RX สลับ · ลืม GND · หรือ ESP32 ไม่ได้รัน bridge

ไม่เขียนอะไรลง /flash ของ M1W
"""
import argparse
import time

import serial

# โค้ดที่จะรันบน M1W (MicroPython) — ส่งเข้า REPL ด้วย exec(<repr>) ให้อยู่บรรทัดเดียว
M1W_CODE = '''
def e3(n, start):
    def rd(ms):
        buf = b''
        t0 = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), t0) < ms:
            x = l.read()
            if x:
                buf += x
            time.sleep_ms(20)
        return [s for s in buf.split(b'\\n') if s.strip()]
    print('flush', rd(300))
    l.write('PING\\n')
    print('PING ->', rd(500))
    l.write('TIME?\\n')
    print('TIME? ->', rd(500))
    ok = 0
    err = 0
    for i in range(start, start + n):
        line = '{"m1w_seq":%d,"m1w_fake":%.1f}' % (i, 20 + (i % 100) * 0.5)
        l.write(line + '\\n')
        r = rd(1000)
        ok += sum(1 for s in r if s.startswith(b'OK'))
        err += sum(1 for s in r if s.startswith(b'ERR'))
        print(line, '->', r)
        time.sleep_ms(2000)
    print('E3_SUMMARY sent', n, 'OK', ok, 'ERR', err)
'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("maix_port")
    ap.add_argument("--count", type=int, default=5)
    ap.add_argument("--start", type=int, default=101,
                    help="เลข m1w_seq ตัวแรก — ตั้งต่างจากรอบก่อน จะได้เห็นบน dashboard ว่าค่าใหม่ขึ้นจริง")
    a = ap.parse_args()

    s = serial.Serial()
    s.port, s.baudrate, s.timeout = a.maix_port, 115200, 0.2
    s.dtr = s.rts = False   # Maix: DTR/RTS ต่อ RST/BOOT ของ K210
    s.open()

    s.write(b"\x03\r\n")
    time.sleep(0.6)
    if b">>>" not in s.read(8192):
        print(f"ไม่เห็น '>>>' บน {a.maix_port} — นี่อาจไม่ใช่ Maix (ESP32 ก็ใช้ CH340) หยุดก่อน")
        return

    setup = [
        "from fpioa_manager import fm; from machine import UART; from Maix import GPIO; from board import board_info; import time",
        "fm.register(board_info.WIFI_EN, fm.fpioa.GPIOHS1, force=True); GPIO(GPIO.GPIOHS1, GPIO.OUT).value(0)",
        "fm.register(9, fm.fpioa.UART1_TX, force=True); fm.register(10, fm.fpioa.UART1_RX, force=True)",
        "l = UART(UART.UART1, 115200, timeout=200, read_buf_len=4096); print('uart1 ok')",
        "exec(%r)" % M1W_CODE,
    ]
    for c in setup:
        s.write(c.encode() + b"\r\n")
        time.sleep(0.5)
        s.read(8192)

    s.write(f"e3({a.count}, {a.start})".encode() + b"\r\n")
    buf = b""
    end = time.time() + a.count * 3.5 + 5
    while time.time() < end and b"E3_SUMMARY" not in buf:
        buf += s.read(4096)
    buf += s.read(4096)
    s.close()

    text = buf.decode("ascii", "backslashreplace")
    print(text.replace("\r", ""))
    if "E3_SUMMARY" in text:
        tail = text.split("E3_SUMMARY", 1)[1].split()
        ok = int(tail[tail.index("OK") + 1])
        print("E3_OK" if ok == a.count else "E3_FAIL")
        print(f"ไปดู ThingsBoard: m1w_seq ต้องขึ้นถึง {a.start + a.count - 1}")
    else:
        print("E3_FAIL (ไม่เห็นสรุปจาก M1W)")


if __name__ == "__main__":
    main()
