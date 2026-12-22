# relay.py — M3 / W3: M1W รับข้อมูลบอร์ดเขียว แล้วส่งต่อขึ้น ThingsBoard ผ่าน ESP32 bridge
#
# เส้นทาง: บอร์ดเขียว ─ESP-NOW→ bridge ─"SENS {...}"→ M1W (ไฟล์นี้) ─{...}→ bridge ─MQTT→ ThingsBoard
# ตัวประเมิน (M5 · evaluator.py) แทรกที่ evaluate() · ไม่มี /flash/model.json = ปิด ส่งต่ออย่างเดียวเหมือนเดิม
#
# รัน (จาก test_scripts/m1w · ไม่เขียน /flash):
#   python -I m1w_run.py COM5 ../../firmware/m1w/link.py ../../firmware/m1w/relay.py --call "run(100)" --until W3_SUMMARY --timeout 130
# ทดสอบตรรกะบนโน้ตบุ๊ก (ไม่ต้องมีบอร์ด): python test_scripts/m1w/relay_selftest.py
#
# สิ่งที่ M1W ตรวจก่อนส่งต่อ (บทเรียน "ข้อความไหลครบ ≠ ระบบใช้งานได้")
#   seq ซ้ำกับตัวก่อน    = ESP-NOW ส่งซ้ำตอน ACK หาย → ไม่ส่งต่อ นับ m1w_dup
#   seq กระโดดไปข้างหน้า = ข้อความหาย (bridge ดับ · คนละช่อง · คิวเต็ม) → นับจำนวนที่หายใน m1w_miss
#   seq ถอยหลัง          = บอร์ดเขียวรีเซ็ต (seq เริ่ม 1 ใหม่) → ไม่ใช่ error · นับ m1w_restart
#   JSON อ่านไม่ออก      = นับ m1w_bad · ไม่ส่งต่อ
#
# คิวขาออก (outbox · เพิ่ม 2026-12-21 หลังทดสอบเน็ตหาย 44 นาที: ข้อความ 45 จาก 88 มาถึง bridge แล้วโดน ERR offline ทิ้ง)
#   ทุกข้อความเข้าคิวก่อน แล้วส่งจากหัวคิว (เก่าสุดก่อน) → ลำดับไม่สลับ
#   ERR offline / ไม่ตอบ → เก็บไว้ ลองใหม่ทุก RETRY_MS · ERR json / long → ทิ้ง นับ m1w_lost (ส่งซ้ำก็ผิดเหมือนเดิม)
#   คิวเต็ม (OUTBOX_MAX) → ทิ้งตัวเก่าสุด นับ m1w_lost · เก็บเป็นสตริง JSON ไม่ใช่ dict (ประหยัด RAM)
#   ส่งซ้ำแล้ว ThingsBoard ได้สองครั้ง (OK หายกลางทาง) ไม่เป็นไร: ts + key เดิม = เขียนทับค่าเดิม
#   ⚠️ ข้อความที่ไม่มี ts (บอร์ดเขียวยังไม่ได้ NTP และ M1W ยังไม่รู้เวลา) ถ้าค้างคิว จะได้เวลาตอนส่งสำเร็จ ไม่ใช่ตอนวัด
#
# สถานะ m1w_* แนบ "ตอนส่งสำเร็จ" กับข้อความใหม่สุดในคิวเท่านั้น
#   เดิมแนบตอนรับ → ข้อความโดนทิ้ง สถานะหายไปด้วย (เน็ตหาย 44 นาที ThingsBoard เห็น m1w_miss = 0 ค้างอยู่)
#   ตอนนี้ส่งไม่ถึง = ยังค้างเป็น "ต้องส่ง" · แนบกับข้อความใหม่สุดเพื่อให้ ts ของสถานะเป็นเวลาล่าสุด
#
# 🚨 โควตา ThingsBoard Free 1M data points/เดือน
#   payload บอร์ดเขียว 8 คีย์ทุก 30 s ≈ 0.69M/เดือน ถ้าเปิดทั้งเดือน · ถ้าแนบสถานะ M1W ทุกข้อความ → เกิน
#   → แนบสถานะทุก STATUS_EVERY ข้อความ หรือเมื่อตัวนับปัญหาเปลี่ยน (9 คีย์ × 288 × 30 ≈ 78k/เดือน · รวม m1w_model + m1w_eval_err)

import time
import ujson

try:
    from link import Link, esp8285_off   # ตอนอยู่ใน /flash
except ImportError:
    pass   # ตอนวางผ่าน REPL — m1w_run.py วาง link.py ไว้ก่อนแล้ว
try:
    import evaluator
except ImportError:
    evaluator = None   # ยังไม่ได้ลง evaluator.py → ส่งต่ออย่างเดียว

STATUS_EVERY = 10     # ข้อความ · 10 × 30 s = แนบสถานะทุก 5 นาที
OUTBOX_MAX = 240      # 240 × 30 s = 2 ชม. · ~200 B/ข้อความ ≈ 48 kB (heap ว่าง ~500 kB · ⬜ วัดบนบอร์ดจริง)
RETRY_MS = 5000       # ส่งไม่ได้แล้วรอเท่านี้ก่อนลองใหม่ (ไม่ถล่ม bridge ตอนมันยังต่อ MQTT ไม่เสร็จ)
FLUSH_BATCH = 10      # ส่งได้กี่ข้อความต่อรอบ loop ก่อนกลับไปรับ SENS
FLUSH_GAP_MS = 200    # เว้นระหว่างข้อความตอนระบายคิวค้าง ≈ 5 ข้อความ/s · ⬜ rate limit ของ ThingsBoard Cloud ยังไม่ได้ตรวจ

# ⬜ ยังไม่ได้ตรวจว่า MaixPy v0.5.0 มี time.ticks_add ไหม → ไม่มีก็บวกตรงๆ
#   (⬜ ไม่รู้ว่า ticks_ms วนรอบที่ค่าเท่าไร · ถ้าวน ช่วงรอลองใหม่ตรงจังหวะวนอาจผิดหนึ่งครั้ง ไม่ทำข้อมูลหาย)
_ticks_add = getattr(time, 'ticks_add', None) or (lambda a, b: a + b)


class Relay:
    def __init__(self, link, ev=None):
        self.l = link
        self.ev = ev           # evaluator.Evaluator หรือ None (ปิด)
        self.last_seq = None
        self.rx = self.bad = self.miss = self.dup = self.restart = 0
        self.fwd = self.fwd_ok = 0
        self.eval_err = 0
        self.late = 0          # ส่งสำเร็จทั้งที่อยู่ในคิวตอน bridge ตอบว่าส่งไม่ได้ (= กู้คืนได้ · โค้ดเดิมจะหาย)
        self.lost = 0          # ทิ้งจากคิว (เต็ม / bridge ปฏิเสธ) + คิว SENS ของ link ล้น
        self.outbox = []       # [seq, ts, json ของ values, ต้องรอ (0/1)]
        self._next_try = 0
        self._sent_sig = None  # ค่าตัวนับตอนสถานะไปถึง bridge ครั้งล่าสุด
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

    def evaluate(self, values, seq_break=False):
        # คืน dict ที่จะแนบไปกับข้อความ (verdict / score / ...) · ไม่มีโมเดล = {} (ไม่เพิ่มคีย์ ไม่กินโควตา)
        # 🚨 ตัวประเมินพังต้องไม่ทำให้ข้อมูลหยุดไหล → จับ exception แล้วตอบ indeterminate + นับ m1w_eval_err
        if self.ev is None:
            return {}
        try:
            return self.ev.evaluate(values, seq_break)
        except Exception as e:
            self.eval_err += 1
            print('eval error', e)
            return {'verdict': 'indeterminate', 'severity': 'warn', 'caveat': 'evaluator_error'}

    def _lost_total(self):
        return self.lost + self.l.n_sens_drop

    def _sig(self):
        return (self.bad, self.miss, self.dup, self.restart, self._lost_total(), self.eval_err)

    def _status_due(self):
        return self._since_status >= STATUS_EVERY or self._sig() != self._sent_sig

    def _status(self):
        return {'m1w_rx': self.rx, 'm1w_bad': self.bad, 'm1w_miss': self.miss,
                'm1w_dup': self.dup, 'm1w_restart': self.restart,
                'm1w_late': self.late, 'm1w_lost': self._lost_total(),
                'm1w_model': self.ev.version() if self.ev else 'none', 'm1w_eval_err': self.eval_err}

    def handle(self, payload):
        # payload = bytes ของ JSON หลัง "SENS " · ตรวจแล้วเข้าคิว · คืน True เมื่อเข้าคิว (ยังไม่ได้ส่ง)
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
        s = values.get('seq')
        # seq ต้องเป็นจำนวนเต็มหรือไม่มีเลย · type() ไม่ใช่ isinstance() เพราะ True เป็น int ด้วย
        # ถ้าปล่อยผ่าน _check_seq จะเจอ TypeError ตอนเทียบ < → หลุดถึง main.py → relay รีสตาร์ต → คิวใน RAM หาย
        if s is not None and type(s) is not int:
            self.bad += 1
            print('bad seq', repr(s))
            return False
        before = (self.miss, self.restart)
        if not self._check_seq(s):
            print('dup seq', s)   # หน้าต่างซ้ำไม่ถึงตัวประเมิน → ไม่โหวตซ้ำในด่าน k ใน m
            return False
        seq_break = (self.miss, self.restart) != before   # หน้าต่างหาย / บอร์ดรีเซ็ต → ด่านต้องล้าง
        # ts = ตอนบอร์ดเขียววัด (ถ้ามันมีเวลาแล้ว) ไม่ใช่ตอน M1W ส่ง · ไม่มี → เวลาของ M1W ตอนรับ (0 = ยังไม่รู้)
        ts = obj.get('ts') if 'values' in obj else None
        if not ts:
            ts = self.l.now_ms()
        out = dict(values)
        out.update(self.evaluate(values, seq_break))
        self.outbox.append([values.get('seq'), ts, ujson.dumps(out), 0])
        if len(self.outbox) > OUTBOX_MAX:
            old = self.outbox.pop(0)
            self.lost += 1
            print('outbox full, dropped seq', old[0])
        self._since_status += 1
        self.fwd += 1
        return True

    def _line(self, item, with_status):
        ts, vjson = item[1], item[2]   # item = [seq, ts, json ของ values, ต้องรอ 0/1]
        if with_status:
            v = ujson.loads(vjson)
            v.update(self._status())
            vjson = ujson.dumps(v)
        if ts:
            return '{"ts":%d,"values":%s}' % (ts, vjson)
        return vjson

    def flush(self):
        # ส่งจากหัวคิว · คืนจำนวนที่ส่งสำเร็จรอบนี้
        if not self.outbox:
            return 0
        if time.ticks_diff(time.ticks_ms(), self._next_try) < 0:
            return 0
        sent = 0
        while self.outbox and sent < FLUSH_BATCH:
            item = self.outbox[0]
            newest = len(self.outbox) == 1
            with_status = newest and self._status_due()
            if with_status:
                sig = self._sig()   # จับก่อนส่ง · ถ้าตัวนับเปลี่ยนระหว่างนี้ รอบหน้าจะส่งใหม่
            r = self.l.send_line(self._line(item, with_status))
            if r == 'ok':
                self.outbox.pop(0)
                self.fwd_ok += 1
                if item[3]:
                    self.late += 1
                if with_status:
                    self._sent_sig = sig
                    self._since_status = 0
                sent += 1
                print('sent seq', item[0], 'late' if item[3] else '', 'status' if with_status else '',
                      'left', len(self.outbox))
                if self.outbox:
                    time.sleep_ms(FLUSH_GAP_MS)
            elif r == 'rejected':
                self.outbox.pop(0)
                self.lost += 1
                print('rejected seq', item[0], self.l.last)
            else:
                for it in self.outbox:   # ทั้งคิวต้องรอ ไม่ใช่แค่หัวคิว (≤ 240 ตัว ทุก 5 s)
                    it[3] = 1
                self._next_try = _ticks_add(time.ticks_ms(), RETRY_MS)
                print(r, 'seq', item[0], 'queued', len(self.outbox))
                break
        return sent


def run(secs=None):
    # secs = None → วนไปเรื่อยๆ (หยุดด้วย Ctrl+C)
    esp8285_off()
    l = Link()
    print('ping', l.ping())
    print('time', l.sync_time())
    # ไม่มีไฟล์ = ปิด · ไฟล์เสีย = Invalid (ตอบ indeterminate/model_invalid ทุกหน้าต่าง แต่ข้อมูลยังไหล)
    ev = evaluator.open_model() if evaluator is not None else None
    print('model', ev.version() if ev else 'none')
    r = Relay(l, ev)
    t0 = time.ticks_ms()
    while secs is None or time.ticks_diff(time.ticks_ms(), t0) < secs * 1000:
        for p in l.pop_sens():
            r.handle(p)
        r.flush()
        time.sleep_ms(20)
    print('W3_SUMMARY rx', r.rx, 'fwd', r.fwd, 'ok', r.fwd_ok, 'bad', r.bad, 'miss', r.miss,
          'dup', r.dup, 'restart', r.restart, 'late', r.late, 'lost', r._lost_total(),
          'queued', len(r.outbox))
    return r
