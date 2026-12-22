"""วางไฟล์ MaixPy (เช่น firmware/m1w/link.py) เข้า REPL ของ M1W แล้วเรียกฟังก์ชัน — ไม่เขียนอะไรลง /flash

ใช้:  python -I m1w_run.py COM5 ../../firmware/m1w/link.py send_fake.py --call "run(5, 201)" --until M2_SUMMARY

ทำไมไม่คัดลอกไฟล์ลง /flash: บอร์ดเป็นของพี่อีกคน · การวางผ่าน REPL หายไปเมื่อรีเซ็ต
  บอร์ดจึงกลับสภาพเดิมทุกครั้ง · ถ้าจะให้ M1W ทำงานเองโดยไม่ต่อโน้ตบุ๊ก ต้องลง /flash (ขอก่อน)

วางยังไง: ใช้ "paste mode" ของ MicroPython (Ctrl+E ... Ctrl+D)
  ต่างจากพิมพ์ทีละบรรทัดตรงที่ REPL ไม่เติมย่อหน้าให้เอง → วางโค้ดหลายบรรทัด (def · class) ได้ตรงๆ
  ส่งเป็นก้อนละ 256 ไบต์เว้นช่วงสั้นๆ กันบัฟเฟอร์รับของ REPL ล้น

--until <คำ>  อ่านผลจนกว่าจะเห็นคำนี้ (หรือหมดเวลา --timeout)
"""
import argparse
import sys
import time
from pathlib import Path

import serial

# คอนโซล Windows ภาษาไทยเป็น cp874 ไม่มีตัวอย่าง '·' ที่อยู่ในคอมเมนต์ของ link.py → print ล้มทั้งสคริปต์
sys.stdout.reconfigure(errors="backslashreplace")


def drain(s, secs):
    buf = b""
    end = time.time() + secs
    while time.time() < end:
        buf += s.read(4096)
    return buf


def paste(s, code):
    s.write(b"\x05")                      # Ctrl+E = เข้า paste mode
    time.sleep(0.2)
    data = code.replace("\r\n", "\n").encode("utf-8")
    for i in range(0, len(data), 256):
        s.write(data[i:i + 256])
        time.sleep(0.03)
    s.write(b"\x04")                      # Ctrl+D = จบ แล้วรันทั้งก้อน
    out = drain(s, 1.0)
    # ดูแค่ Traceback: REPL ทวนโค้ดที่วางกลับมาด้วย คำว่า "Error" จึงโผล่จากโค้ดเอง (เช่น except ValueError) = เตือนผิด
    # 🚨 คำว่า Traceback ในคอมเมนต์ของไฟล์ที่วางก็ทำให้เตือนผิดแบบเดียวกัน (เจอ 2026-12-22 กับ eval_board_check.py) → ห้ามเขียนคำนี้ในไฟล์ที่วาง
    if b"Traceback" in out:
        print(out.decode("utf-8", "replace"))
        sys.exit("วางโค้ดไม่ผ่าน — ดู error ข้างบน")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("port")
    ap.add_argument("files", nargs="+")
    ap.add_argument("--call", default="", help="นิพจน์ที่จะเรียกหลังวางไฟล์ครบ เช่น run(5, 201)")
    ap.add_argument("--until", default="", help="อ่านผลจนเห็นคำนี้")
    ap.add_argument("--timeout", type=float, default=40.0)
    a = ap.parse_args()

    s = serial.Serial()
    s.port, s.baudrate, s.timeout = a.port, 115200, 0.1
    s.dtr = s.rts = False   # Maix: DTR/RTS ต่อ RST/BOOT ของ K210 — ต้องต่ำก่อน open()
    s.open()

    s.write(b"\x03\r\n")
    if b">>>" not in drain(s, 0.8):
        sys.exit(f"ไม่เห็น '>>>' บน {a.port} — อาจไม่ใช่ Maix (ESP32 ก็ใช้ CH340)")

    for f in a.files:
        paste(s, Path(f).read_text(encoding="utf-8"))
        print(f"วางแล้ว: {f}")

    if a.call:
        s.write(a.call.encode() + b"\r\n")
        buf = b""
        end = time.time() + a.timeout
        while time.time() < end:
            buf += s.read(4096)
            if a.until and a.until.encode() in buf:
                buf += drain(s, 0.5)
                break
            if not a.until and buf.rstrip().endswith(b">>>"):
                break
        print(buf.decode("utf-8", "replace").replace("\r", ""))
        if a.until and a.until.encode() not in buf:
            print(f"ไม่เห็น '{a.until}' ภายใน {a.timeout:.0f} s")
    s.close()


if __name__ == "__main__":
    main()
