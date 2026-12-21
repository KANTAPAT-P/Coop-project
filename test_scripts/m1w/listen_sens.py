# listen_sens.py — ขั้น W2: M1W ฟังบรรทัด "SENS {...}" ที่ ESP32 bridge ส่งต่อมาจากบอร์ดเขียว (ESP-NOW)
#
# รันบน M1W ผ่าน REPL (จาก test_scripts/m1w):
#   python -I m1w_run.py COM5 ../../firmware/m1w/link.py listen_sens.py --call "listen(100)" --until W2_SUMMARY --timeout 130
# ต้องมี: bridge แฟลชด้วย ESPNOW_FORWARD_TO_LINK 1 · บอร์ดเขียวส่งอยู่ (ทุก 30 s)
# ผ่าน = PING ได้ True (สาย M1W → bridge ยังดี + bridge มีไฟ) · ได้ SENS ทุก ~30 s · seq ไล่ต่อ gaps 0
# แค่ฟังอย่างเดียว ไม่ส่งอะไรขึ้น ThingsBoard (นั่นคือ W3)

import time
import ujson

try:
    from link import Link, esp8285_off   # ตอนอยู่ใน /flash
except ImportError:
    pass   # ตอนวางผ่าน REPL — m1w_run.py วาง link.py ไว้ก่อนแล้ว


def _seq(obj):
    # payload ของบอร์ดเขียวมีสองรูป: {...} หรือ {"ts":ms,"values":{...}}
    v = obj.get('values', obj)
    return v.get('seq')


def listen(secs=100):
    esp8285_off()
    l = Link()
    print('ping', l.ping())     # False = bridge ไม่มีไฟ / ไม่ได้รัน / สาย IO9 หลุด
    n = bad = gaps = other = 0
    last = None
    seqs = []
    t0 = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), t0) < secs * 1000:
        for ln in l._poll():        # SENS ถูกแยกเข้า l.sens แล้ว ที่เหลือคือบรรทัดอื่น
            other += 1              # TIME ทุก 60 s เป็นปกติ
            print('other', ln[:60])
        for p in l.pop_sens():
            try:
                s = _seq(ujson.loads(p.decode()))
            except Exception as e:
                bad += 1
                print('bad', e, p[:60])
                continue
            n += 1
            seqs.append(s)
            if last is not None and s is not None and s != last + 1:
                gaps += 1
            last = s
            print('SENS', time.ticks_diff(time.ticks_ms(), t0) // 1000, 's', p[:115])
        time.sleep_ms(20)
    print('W2_SUMMARY sens', n, 'bad', bad, 'gaps', gaps, 'other', other, 'seqs', seqs)
