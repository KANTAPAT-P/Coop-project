# evaluator.py — M5: ตัวประเมินบน M1W (Edge AI) · โครง ยังไม่มีโมเดลจริง
#
# รับค่าของหนึ่งหน้าต่าง (dict ที่ relay.py ได้จากบอร์ดเขียว / ESP32) → ตอบ verdict
# ตรรกะเดียวกับ src/service/ingest.py + src/models/detector.py (ที่ทดสอบกับ MAFAULDA แล้ว)
# ต่างกันที่เส้นฐาน: ที่นี่เป็น mean/sd ต่อ "ระดับความเร็ว" (พัดลมมีเป็นขั้น) ไม่ใช่เส้นตรงตาม rot_hz
#
# 🚨 ห้ามตั้งเกณฑ์จริงจาก MPU6050 บนบอร์ดเขียว (fs 1 kHz · แบนด์วิดท์ ≤ 260 Hz · ไม่ใช่เซ็นเซอร์ตัวจริง)
#    โมเดลจริงต้องเทรนจากข้อมูลปกติของ ADXL345 + พัดลม (CLAUDE.md หัวข้อ 7) · ตอนนี้ใช้ทดสอบโค้ดเท่านั้น
#    ไม่มีไฟล์โมเดล → ตัวประเมินปิด · relay ส่งต่อเหมือนเดิมทุกอย่าง (ไม่มีคีย์ verdict)
#
# verdict มี 4 ค่า (เหมือน src/service/schema.py VERDICTS)
#   normal           อยู่ในขอบเขตปกติของระดับที่เปิดอยู่
#   unknown_anomaly  ผ่านด่าน k ใน m แล้ว (หรือเกิน hard_z) · ยังไม่รู้ชนิด เพราะยังไม่มีชั้น 2
#   fault            หลุดขอบเขตและรู้ชนิด — ยังไม่ได้ทำ (ไม่มีโค้ดส่งค่านี้)
#   indeterminate    ตรวจไม่ได้ ≠ normal · เหตุผลอยู่ในคีย์ caveat
# severity: info (ปกติ) · warn (หน้าต่างเดียวผิดปกติแต่ยังไม่ผ่านด่าน / ตั้งค่าผิด) · alarm (ปลุกคน)
#
# ลำดับการตรวจสำคัญ: ตัดกรณี "ตรวจไม่ได้" ออกก่อนเทียบเกณฑ์ (บทเรียน ingest.py)
#   1 ไม่รู้ระดับความเร็ว           → indeterminate level_unknown   (ห้ามเดาว่า "ใกล้ระดับไหน" = กับดักขอบเขต 3 ระดับ)
#   2 fs ที่วัดได้ไม่ตรงกับที่เทรน    → indeterminate fs_mismatch (warn · ตั้งค่าผิด ไม่หายเอง)
#   3 FIFO ล้นในคาบนี้             → indeterminate fifo_overflow   (ตัวอย่างหาย = แกนเวลาหด)
#   4 ไม่มีตัวชี้วัดที่ใช้ได้เลย       → indeterminate no_usable_features
#   5 ประเมิน: z ต่อตัวชี้วัด → โหวต (|z| > z_feat ≥ vote_min ตัว) → ด่าน k ใน m
#   ⬜ ยังไม่มีด่าน "เครื่องหยุด" (ต้องได้กำลังไฟจาก PZEM ก่อน)
#
# ด่าน k ใน m ถูกล้างเมื่อ (หน้าต่างที่หาย = ไม่รู้ ไม่ใช่ปกติ · CLAUDE.md หัวข้อ 7)
#   seq กระโดด / บอร์ดรีเซ็ต (relay บอกมาทาง seq_break) · ระดับเปลี่ยน · หน้าต่างที่ตรวจไม่ได้
#   ⚠️ ราคา: ความเสียหายที่มีอยู่จริงต้องรอ k หน้าต่างใหม่หลังทุกครั้งที่ล้าง (เตือนช้าลง ไม่ใช่เตือนผิด)
#   หน้าต่างซ้ำถูก relay กรองก่อนถึงที่นี่ → ไม่โหวตซ้ำ
#
# คีย์ที่ส่งออก (ห้ามขึ้นต้น m1w_ ไม่งั้น bridge ส่งไป bridge-01 แทน fan01 · ดู route.c)
#   verdict ทุกหน้าต่าง · score (max |z|) เมื่อประเมินได้ · severity เฉพาะเมื่อไม่ใช่ info
#   caveat เฉพาะ indeterminate / immediate · worst (ตัวชี้วัดที่ |z| สูงสุด) เฉพาะเมื่อผิดปกติ
#   🚨 โควตา Free 1M data points/เดือน: บอร์ดเขียว 8 คีย์ + verdict + score = 10 คีย์ × 2,880 × 30 ≈ 0.86M
#      + สถานะ M1W ~78k ≈ 0.94M ถ้าเปิดทั้งเดือน · ทุกคีย์ที่ส่งทุกหน้าต่างเพิ่ม ~86k/เดือน
#
# ไฟล์โมเดล (JSON · ไม่ใช่ pickle) — สร้างบนโน้ตบุ๊กจากข้อมูลปกติ แล้วคัดลง /flash/model.json
#   {"kind": "level-z", "version": 1, "model_version": "test-0",
#    "features": ["rms_x", "rms_y", "rms_z"],
#    "log": [true, true, true],                 # ไม่ใส่ = ไม่ log ทุกตัว · log ก่อน z (rms เบ้ขวา)
#    "levels": {"default": {"mean": [...], "sd": [...]}},
#    "default_level": "default",                # ใช้เมื่อข้อความไม่บอกระดับ · ได้เฉพาะโมเดลระดับเดียว
#    "z_feat": 3.0, "vote_min": 2, "hard_z": null, "k": 5, "m": 6,
#    "fs_hz": 1000.0, "fs_tol": 0.02}
#   mean/sd คิดบนค่าหลัง log (ถ้า log) · sd ไม่ใช่ MAD (ข้อมูลเทรนปกติทั้งหมด ไม่มีค่าผิดปกติให้ทน)
#   🚨 k, m, vote_min, z_feat, hard_z ต้องตั้งจากเป้าเตือนผิดต่อวันบนข้อมูลปกติ ห้ามเดา (บทเรียน hard_z = 12)
#
# เขียนให้รันได้ทั้ง MaixPy (MicroPython ~1.11 · ไม่มี f-string · ไม่มี numpy) และ CPython (selftest)
# ทดสอบ: python test_scripts/m1w/evaluator_selftest.py  (เทียบด่านกับ detector.AlarmGate ด้วย)

import math

try:
    import ujson as json
except ImportError:
    import json

VERDICTS = ('normal', 'unknown_anomaly', 'fault', 'indeterminate')
MODEL_KIND = 'level-z'
MODEL_VERSION = 1
MODEL_PATH = '/flash/model.json'

_INF = float('inf')


# จำนวนจริงที่ใช้คำนวณได้ (ไม่ใช่ NaN / ±inf) · v == v เป็นเท็จเฉพาะ NaN
def _finite(v):
    return v == v and v != _INF and v != -_INF


# เป็นตัวเลข (int/float) จริงไหม · ไม่นับ bool
def _is_num(v):
    # type() ไม่ใช่ isinstance() เพราะ True เป็น int ด้วย
    return type(v) in (int, float)


def check_model(m):
    # คืนรายการปัญหา (ว่าง = ใช้ได้) · ไม่โยน exception เพื่อให้ selftest ตรวจทีละข้อได้
    # ไล่ตรวจทีละฟิลด์ของไฟล์โมเดล: ชนิด/เวอร์ชัน → ชื่อตัวชี้วัด → mean/sd ทุกระดับ → ค่าเกณฑ์ → fs
    p = []
    if not isinstance(m, dict):
        return ['model is not an object']
    if m.get('kind') != MODEL_KIND:
        p.append('kind must be %s' % MODEL_KIND)
    if m.get('version') != MODEL_VERSION:
        p.append('version must be %d' % MODEL_VERSION)
    mv = m.get('model_version')
    if not isinstance(mv, str) or not mv:
        p.append('model_version missing')
    feats = m.get('features')
    if not isinstance(feats, list) or not feats:
        return p + ['features missing']
    n = len(feats)
    # ชื่อตัวชี้วัดต้องเป็นสตริง และห้ามขึ้นต้น m1w_ (ไม่งั้นผลจะไปผิด device)
    for f in feats:
        if not isinstance(f, str) or f.startswith('m1w_'):
            p.append('bad feature name %r' % (f,))
    lg = m.get('log', [False] * n)
    if not isinstance(lg, list) or len(lg) != n:
        p.append('log must be a list of %d' % n)
    levels = m.get('levels')
    if not isinstance(levels, dict) or not levels:
        p.append('levels missing')
    else:
        # ทุกระดับความเร็วต้องมี mean/sd ครบทุกตัวชี้วัด เป็นตัวเลขจริง และ sd > 0 (หารด้วยศูนย์ไม่ได้)
        for name in levels:
            lv = levels[name]
            mean = lv.get('mean') if isinstance(lv, dict) else None
            sd = lv.get('sd') if isinstance(lv, dict) else None
            if not isinstance(mean, list) or len(mean) != n:
                p.append('level %s: mean must have %d values' % (name, n))
            elif not all(_is_num(v) and _finite(v) for v in mean):
                p.append('level %s: mean not finite' % name)
            if not isinstance(sd, list) or len(sd) != n:
                p.append('level %s: sd must have %d values' % (name, n))
            elif not all(_is_num(v) and _finite(v) and v > 0 for v in sd):
                p.append('level %s: sd must be > 0' % name)
    dl = m.get('default_level')
    # ระดับปริยายต้องมีอยู่จริง และใช้ได้เฉพาะโมเดลที่มีระดับเดียว
    if dl is not None:
        if not isinstance(levels, dict) or dl not in levels:
            p.append('default_level not in levels')
        elif len(levels) != 1:
            # หลายระดับแล้วมีค่าปริยาย = ข้อความที่ไม่บอกระดับจะถูกเทียบกับระดับที่อาจไม่ได้เปิดอยู่
            p.append('default_level allowed only with a single level')
    # ค่าเกณฑ์ของด่าน: 1 ≤ k ≤ m · vote_min ไม่เกินจำนวนตัวชี้วัด · z_feat / hard_z เป็นบวก
    k, mm, vm = m.get('k'), m.get('m'), m.get('vote_min')
    if type(k) is not int or type(mm) is not int or not 1 <= k <= mm:
        p.append('need integers 1 <= k <= m')
    if type(vm) is not int or not 1 <= vm <= n:
        p.append('vote_min must be 1..%d' % n)
    zf = m.get('z_feat')
    if not _is_num(zf) or not zf > 0:
        p.append('z_feat must be > 0')
    hz = m.get('hard_z')
    if hz is not None and (not _is_num(hz) or not hz > 0):
        p.append('hard_z must be > 0 or null')
    fs = m.get('fs_hz')
    if not _is_num(fs) or not fs > 0:
        p.append('fs_hz must be > 0')
    tol = m.get('fs_tol', 0.02)
    if not _is_num(tol) or not 0 < tol < 0.5:
        p.append('fs_tol must be in (0, 0.5)')
    return p


def load_model(path=MODEL_PATH):
    # ไม่มีไฟล์ → None (ตัวประเมินปิด) · มีไฟล์แต่ผิด → ValueError (ต้องส่งเสียง ไม่ใช่ปิดเงียบๆ)
    # อ่านไฟล์ทั้งก้อน · ไม่มีไฟล์ (OSError) = ไม่ได้ลงโมเดล → ปิดตัวประเมิน
    try:
        with open(path) as f:   # with เสมอ: MaixPy file handle รั่วแล้ว open() ได้ ENOENT (CLAUDE.md)
            txt = f.read()
    except OSError:
        return None
    m = json.loads(txt)
    prob = check_model(m)
    if prob:                     # มีไฟล์แต่ค่าผิด → แจ้งเป็น error พร้อมรายการปัญหา
        raise ValueError('bad model %s: %s' % (path, '; '.join(prob)))
    return m


class Invalid:
    # ไฟล์โมเดลมีแต่ใช้ไม่ได้ → ทุกหน้าต่างตอบ indeterminate (warn) · ข้อมูลดิบยังไหลขึ้น ThingsBoard ตามปกติ
    # ไม่โยน exception ต่อ เพราะ main.py จะรีสตาร์ต relay วนไม่จบ = ข้อมูลหยุดทั้งหมดเพราะโมเดลพังไฟล์เดียว
    def __init__(self, reason):
        self.reason = reason
        self.counts = {}

    def version(self):
        return 'invalid'

    def evaluate(self, values, seq_break=False):
        self.counts['indeterminate'] = self.counts.get('indeterminate', 0) + 1
        return {'verdict': 'indeterminate', 'severity': 'warn', 'caveat': 'model_invalid'}


def open_model(path=MODEL_PATH):
    # ไม่มีไฟล์ → None (ปิด · ไม่เพิ่มคีย์) · ใช้ได้ → Evaluator · มีแต่เสีย → Invalid (ส่งเสียงทุกหน้าต่าง)
    try:
        m = load_model(path)
    except Exception as e:   # ValueError จาก check_model · JSON เสีย
        print('model invalid:', e)
        return Invalid(str(e))
    return Evaluator(m) if m is not None else None


class Gate:
    # ด่าน k ใน m — พฤติกรรมเดียวกับ src/models/detector.py AlarmGate (selftest เทียบให้)
    def __init__(self, k, m, hard_z=None):
        if not 1 <= k <= m:
            raise ValueError('need 1 <= k <= m')
        self.k, self.m, self.hard_z = k, m, hard_z
        self.hist = []

    # ใส่ผลของหน้าต่างล่าสุด (ผิดปกติไหม) แล้วตัดสินว่าถึงขั้นเตือนหรือยัง
    #   เตือนเมื่อ: ใน m หน้าต่างล่าสุดผิดปกติ ≥ k หน้าต่าง  หรือ  max_z เกิน hard_z (เตือนทันที)
    def update(self, anomaly, max_z=0.0):
        self.hist.append(bool(anomaly))
        if len(self.hist) > self.m:      # เก็บแค่ m หน้าต่างล่าสุด (หน้าต่างเลื่อน)
            self.hist.pop(0)
        votes = sum(1 for a in self.hist if a)
        immediate = self.hard_z is not None and max_z > self.hard_z
        return {'alarm': votes >= self.k or immediate, 'immediate': immediate,
                'votes': votes, 'window': len(self.hist), 'needed': self.k}

    # ล้างประวัติ (ลำดับหน้าต่างขาด → เริ่มนับใหม่)
    def reset(self):
        self.hist = []


# Evaluator = ตัวประเมินที่ใช้งานจริง · evaluate() รับหนึ่งหน้าต่าง คืน dict ผล (verdict ...)
class Evaluator:
    # ตรวจไฟล์โมเดลซ้ำ (เผื่อสร้างตรงจาก dict) แล้วเตรียมด่าน k ใน m
    def __init__(self, model):
        prob = check_model(model)
        if prob:
            raise ValueError('; '.join(prob))
        self.m = model
        self.feats = model['features']
        self.log = model.get('log', [False] * len(self.feats))
        self.gate = Gate(model['k'], model['m'], model.get('hard_z'))
        self.level = None          # ระดับของหน้าต่างก่อนหน้า (ไว้ล้างด่านเมื่อเปลี่ยน)
        self.counts = {}           # verdict → จำนวน (ไว้ดีบัก/สรุปท้ายรอบ)
        self.resets = 0

    def version(self):
        return self.m['model_version']

    # ล้างด่าน · นับเฉพาะครั้งที่มีประวัติให้ล้างจริง
    def _reset(self):
        if self.gate.hist:
            self.resets += 1
        self.gate.reset()

    # ประกอบ dict ผลลัพธ์ · ใส่ severity เฉพาะเมื่อไม่ใช่ info · ใส่คีย์เสริมเฉพาะที่ไม่ใช่ None (ประหยัดโควตา)
    def _out(self, verdict, severity, **kw):
        self.counts[verdict] = self.counts.get(verdict, 0) + 1
        out = {'verdict': verdict}
        if severity != 'info':
            out['severity'] = severity
        for key in kw:
            if kw[key] is not None:
                out[key] = kw[key]
        return out

    def _indeterminate(self, why, severity='info'):
        # หน้าต่างที่ตรวจไม่ได้ไม่โหวต และทำให้ลำดับของด่านขาด → ล้าง
        self._reset()
        return self._out('indeterminate', severity, caveat=why)

    # ประเมินหนึ่งหน้าต่าง · ตัดกรณีตรวจไม่ได้ทีละข้อก่อน (1–3) แล้วค่อยคำนวณ z (4) และผ่านด่าน (5)
    def evaluate(self, values, seq_break=False):
        if seq_break:                    # relay บอกว่าลำดับขาด → ล้างด่าน
            self._reset()

        # 1 — ระดับความเร็ว
        lv = values.get('level')
        if lv is None:                   # ข้อความไม่บอกระดับ → ใช้ค่าปริยาย (ถ้ามี)
            lv = self.m.get('default_level')
        if not isinstance(lv, str) or lv not in self.m['levels']:   # ระดับที่โมเดลไม่รู้จัก
            self.level = None
            return self._indeterminate('level_unknown')
        if self.level is not None and lv != self.level:   # เปลี่ยนระดับ → ประวัติเดิมเทียบกับเส้นฐานอื่น ล้าง
            self._reset()
        self.level = lv

        # 2 — fs ที่วัดได้จริง (ไม่ใช่ค่าที่ประกาศ) ต้องตรงกับที่เทรน
        fs = values.get('fs_hz')
        fs0 = self.m['fs_hz']
        if not _is_num(fs) or not _finite(fs) or abs(fs - fs0) > self.m.get('fs_tol', 0.02) * fs0:
            return self._indeterminate('fs_mismatch', 'warn')

        # 3 — FIFO ล้นในคาบนี้ (ไม่มีคีย์ = ไม่รู้ = ถือว่าตรวจไม่ได้)
        ovf = values.get('fifo_ovf')
        if not _is_num(ovf) or ovf != 0:
            return self._indeterminate('fifo_overflow')

        # 4 — z ต่อตัวชี้วัด
        ref = self.m['levels'][lv]
        zs = []
        # วนทุกตัวชี้วัดในโมเดล: ข้ามตัวที่ไม่มี/ไม่ใช่ตัวเลข · log ถ้ากำหนด · z = (ค่า − mean) / sd ของระดับนี้
        for i in range(len(self.feats)):
            v = values.get(self.feats[i])
            if not _is_num(v) or not _finite(v):   # ไม่มีค่า / NaN → ข้ามตัวนี้
                continue
            if self.log[i]:
                if v <= 0:               # log ของค่า ≤ 0 ไม่ได้ → ข้าม
                    continue
                v = math.log(v)
            zs.append(((v - ref['mean'][i]) / ref['sd'][i], self.feats[i]))
        if not zs:
            return self._indeterminate('no_usable_features')

        zf = self.m['z_feat']
        n_exceed = sum(1 for z in zs if abs(z[0]) > zf)   # จำนวนตัวชี้วัดที่หลุดเกณฑ์ (โหวต)
        worst = zs[0]
        for z in zs:                     # หาตัวที่ |z| สูงสุด (บอกว่าแกน/ตัวไหนผิดปกติที่สุด)
            if abs(z[0]) > abs(worst[0]):
                worst = z
        max_z = abs(worst[0])
        anomaly = n_exceed >= self.m['vote_min']

        # 5 — ด่าน k ใน m
        g = self.gate.update(anomaly, max_z)
        score = round(max_z, 2)
        if g['alarm']:                   # ผ่านด่านแล้ว → ผิดปกติจริง ปลุกคน
            return self._out('unknown_anomaly', 'alarm', score=score, worst=worst[1],
                             caveat='immediate_hard_threshold' if g['immediate'] else None)
        if anomaly:
            # หน้าต่างเดียวผิดปกติ ยังไม่ผ่านด่าน — บอกไว้ แต่ยังไม่ปลุกคน
            return self._out('normal', 'warn', score=score, worst=worst[1])
        return self._out('normal', 'info', score=score)
