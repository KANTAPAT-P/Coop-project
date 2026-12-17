# send_fake.py — ขั้น M2: M1W ส่งค่าปลอมผ่าน ESP32 ขึ้น ThingsBoard
#
# ไฟล์นี้รันบน M1W แต่เป็นตัวทดสอบ จึงอยู่ใน test_scripts · โค้ดที่ใช้จริงคือ firmware/m1w/link.py
# รันผ่าน REPL (จาก test_scripts/m1w):
#   python -I m1w_run.py COM5 ../../firmware/m1w/link.py send_fake.py --call "run(5, 201)" --until M2_SUMMARY
# ผ่าน = OK ครบ n และบน ThingsBoard m1w_seq ขึ้นถึงเลขสุดท้าย · เวลาบน dashboard = เวลาที่ M1W ใส่

import time

try:
    from link import Link, esp8285_off   # ตอนอยู่ใน /flash
except ImportError:
    pass   # ตอนวางผ่าน REPL — m1w_run.py วาง link.py ไว้ก่อนแล้ว


def run(n=5, start=1, period_ms=2000):
    esp8285_off()
    l = Link()
    print('ping', l.ping())
    print('time', l.sync_time())   # 0 = ESP32 ยังไม่รู้เวลา (ยังไม่ได้เน็ต/NTP)
    for i in range(start, start + n):
        ok = l.send({'m1w_seq': i, 'm1w_fake': 20 + (i % 100) * 0.5})
        print(i, ok, l.last)
        time.sleep_ms(period_ms)
    print('M2_SUMMARY sent', l.n_sent, 'OK', l.n_ok, 'ERR', l.n_err)
    return l
