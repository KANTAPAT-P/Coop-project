"""ขั้น E1: โน้ตบุ๊กทำตัวเป็น M1W — ส่ง JSON ทีละบรรทัดผ่านสาย USB-TTL เข้า ESP32 ตัวส่งต่อ

ต่อสาย (ข้ามสาย):  USB-TTL TXD -> ESP32 GPIO16 · USB-TTL RXD <- ESP32 GPIO17 · GND -- GND
                  ห้ามต่อ 3V3 / 5V ของสาย USB-TTL (ESP32 ได้ไฟจาก USB ของตัวเอง)

ใช้:  python -I send_lines.py COM6 [--count 5] [--period 5] [--bad]

นับสองฝั่ง (บทเรียน QoS 1 ใน CLAUDE.md): จำนวนที่ส่ง เทียบกับ OK ที่ ESP32 ตอบ
แล้วไปดูบน ThingsBoard ว่าค่า seq ขึ้นครบ — OK ยังแค่แปลว่าเข้าคิว MQTT
--bad ส่งบรรทัดเสียปนไปด้วย ต้องได้ ERR ทุกบรรทัดเสีย และต้องไม่ขึ้น ThingsBoard (ทดสอบสองทาง)
"""
import argparse
import json
import time

import serial

BAD_LINES = [
    b'{"seq": 1, "broken": ',          # ขาดกลางทาง
    b"not json at all",
    b'{"a":1}} trailing',
    b'{"ctl":"\x01\x02"}',             # อักขระควบคุม = ขยะจาก baud ผิด
]


def read_replies(s, wait):
    end = time.time() + wait
    buf = b""
    while time.time() < end:
        buf += s.read(256)
    return [ln.decode("ascii", "backslashreplace") for ln in buf.split(b"\n") if ln.strip()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("port")
    ap.add_argument("--count", type=int, default=5)
    ap.add_argument("--period", type=float, default=5.0)
    ap.add_argument("--bad", action="store_true")
    a = ap.parse_args()

    s = serial.Serial()
    s.port, s.baudrate, s.timeout = a.port, 115200, 0.1
    s.dtr = s.rts = False
    s.open()
    print("pre:", read_replies(s, 0.5))

    s.write(b"PING\n")
    print("PING ->", read_replies(s, 0.5))
    s.write(b"TIME?\n")
    print("TIME? ->", read_replies(s, 0.5))

    sent = ok = err = 0
    for i in range(1, a.count + 1):
        line = json.dumps({"m1w_seq": i, "m1w_fake": round(20 + i * 0.5, 2)}, separators=(",", ":"))
        s.write(line.encode() + b"\n")
        sent += 1
        rep = read_replies(s, 1.0)
        ok += sum(r.startswith("OK") for r in rep)
        err += sum(r.startswith("ERR") for r in rep)
        print(f"sent {line} -> {rep}")
        if a.bad and i == 1:
            for b in BAD_LINES:
                s.write(b + b"\n")
                rep = read_replies(s, 0.6)
                print(f"bad {b!r} -> {rep}")
                if not any(r.startswith("ERR") for r in rep):
                    print("  !! bad line was NOT rejected")
        time.sleep(max(0.0, a.period - 1.0))

    s.close()
    print(f"\nsummary: sent {sent}  OK {ok}  ERR {err}")
    print("next: ThingsBoard -> device -> Latest telemetry: m1w_seq must reach", a.count)


if __name__ == "__main__":
    main()
