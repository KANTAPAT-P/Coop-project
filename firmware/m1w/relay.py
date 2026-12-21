# relay.py — M3 / W3: M1W รับข้อมูลบอร์ดเขียว แล้วส่งต่อขึ้น ThingsBoard ผ่าน ESP32 bridge
#
# เส้นทาง: บอร์ดเขียว ─ESP-NOW→ bridge ─"SENS {...}"→ M1W (ไฟล์นี้) ─{...}→ bridge ─MQTT→ ThingsBoard
# ตอนนี้ M1W แค่ตรวจและส่งต่อ · ตัวประเมิน (M5 · z-score + โหวต + ด่าน k ใน m) จะมาแทรกที่ evaluate()
#
# รัน (จาก test_scripts/m1w · ไม่เขียน /flash):
#   python -I m1w_run.py COM5 ../../firmware/m1w/link.py ../../firmware/m1w/relay.py --call "run(100)" --until W3_SUMMARY --timeout 130
#
# สิ่งที่ M1W ตรวจก่อนส่งต่อ (บทเรียน "ข้อความไหลครบ ≠ ระบบใช้งานได้")
#   seq ซ้ำกับตัวก่อน    = ESP-NOW ส่งซ้ำตอน ACK หาย → ไม่ส่งต่อ นับ m1w_dup
#   seq กระโดดไปข้างหน้า = ข้อความหาย (bridge ดับ · คนละช่อง · คิวเต็ม) → นับจำนวนที่หายใน m1w_miss
#   seq ถอยหลัง          = บอร์ดเขียวรีเซ็ต (seq เริ่ม 1 ใหม่) → ไม่ใช่ error · นับ m1w_restart
#   JSON อ่านไม่ออก      = นับ m1w_bad · ไม่ส่งต่อ
#
# 🚨 โควตา ThingsBoard Free 1M data points/เดือน
#   payload บอร์ดเขียว 8 คีย์ทุก 30 s ≈ 0.69M/เดือน ถ้าเปิดทั้งเดือน · ถ้าแนบสถานะ M1W 5 คีย์ทุกข้อความ → 1.1M เกิน
#   → แนบสถานะทุก STATUS_EVERY ข้อความ หรือทันทีที่ bad/miss/dup/restart/คิวล้น เพิ่มขึ้น

import time
import ujson

try:
    from link import Link, esp8285_off   # ตอนอยู่ใน /flash
except ImportError:
    pass   # ตอนวางผ่าน REPL — m1w_run.py วาง link.py ไว้ก่อนแล้ว

STATUS_EVERY = 10    # ข้อความ · 10 × 30 s = แนบสถานะทุก 5 นาที (5 คีย์ × 288 × 30 ≈ 43k/เดือน)


class Relay:
    def __init__(self, link):
        self.l = link
        self.last_seq = None
        self.rx = self.bad = self.miss = self.dup = self.restart = 0
        self.fwd = self.fwd_ok = 0
        self._status_sig = None   # ค่าตัวนับปัญหาตอนแนบสถานะครั้งล่าสุด
        self._since_status = STATUS_EVERY   # แนบสถานะกับข้อความแรกเสมอ

    def _check_seq(self, s):
        # คืน True = ส่งต่อ · False = ซ้ำ ไม่ส่ง
        if s is None or self.last_seq is None:
            self.last_seq = s
            return True
        if s == self.last_seq:
            self.dup += 1
            return False
        if s < self.last_seq:
            self.restart += 1
        elif s > self.last_seq + 1:
            self.miss += s - self.last_seq - 1
        self.last_seq = s
        return True

    def evaluate(self, values):
        # ⬜ M5: ตัวประเมินจะอยู่ตรงนี้ (คืน dict ของผลเช่น verdict / score ให้แนบไปด้วย)
        # ตอนนี้ยังไม่ประเมิน เพราะ MPU6050 บนบอร์ดเขียวใช้ตั้งเกณฑ์จริงไม่ได้ (ต้องรอ ADXL345)
        return {}

    def _status(self):
        sig = (self.bad, self.miss, self.dup, self.restart, self.l.n_sens_drop)
        self._since_status += 1
        if self._since_status < STATUS_EVERY and sig == self._status_sig:
            return {}
        self._since_status = 0
        self._status_sig = sig
        return {'m1w_rx': self.rx, 'm1w_bad': self.bad, 'm1w_miss': self.miss,
                'm1w_dup': self.dup, 'm1w_restart': self.restart}

    def handle(self, payload):
        # payload = bytes ของ JSON หลัง "SENS " · คืน True เมื่อส่งต่อแล้วได้ OK
        self.rx += 1
        try:
            obj = ujson.loads(payload.decode())
        except Exception as e:
            self.bad += 1
            print('bad', e, payload[:60])
            return False
        # บอร์ดเขียวส่งได้สองรูป: {...} หรือ {"ts":ms,"values":{...}}
        values = obj.get('values', obj) if isinstance(obj, dict) else None
        if not isinstance(values, dict):
            self.bad += 1
            print('bad shape', payload[:60])
            return False
        if not self._check_seq(values.get('seq')):
            print('dup seq', values.get('seq'))
            return False
        # ts = ตอนบอร์ดเขียววัด (ถ้ามันมีเวลาแล้ว) ไม่ใช่ตอน M1W ส่ง · ไม่มี → ใช้เวลาของ M1W
        ts = obj.get('ts') if 'values' in obj else None
        out = dict(values)
        out.update(self.evaluate(values))
        out.update(self._status())
        self.fwd += 1
        ok = self.l.send(out, ts=ts)
        if ok:
            self.fwd_ok += 1
        return ok


def run(secs=None):
    # secs = None → วนไปเรื่อยๆ (หยุดด้วย Ctrl+C)
    esp8285_off()
    l = Link()
    print('ping', l.ping())
    print('time', l.sync_time())
    r = Relay(l)
    t0 = time.ticks_ms()
    while secs is None or time.ticks_diff(time.ticks_ms(), t0) < secs * 1000:
        for p in l.pop_sens():
            ok = r.handle(p)
            print('fwd', time.ticks_diff(time.ticks_ms(), t0) // 1000, 's seq', r.last_seq,
                  'OK' if ok else 'NOT', l.last)
        time.sleep_ms(20)
    print('W3_SUMMARY rx', r.rx, 'fwd', r.fwd, 'ok', r.fwd_ok, 'bad', r.bad, 'miss', r.miss,
          'dup', r.dup, 'restart', r.restart, 'qdrop', l.n_sens_drop)
    return r
