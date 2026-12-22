# eval_board_check.py — รัน evaluator.py บน MaixPy จริงผ่าน REPL (ไม่เขียน /flash)
#
# ใช้ (จาก test_scripts/m1w):
#   python -I m1w_run.py COM5 ../../firmware/m1w/evaluator.py eval_board_check.py --call "check()" --until EVAL_SUMMARY --timeout 60
#
# ตอบสามคำถามที่ evaluator_selftest.py บนโน้ตบุ๊กตอบไม่ได้
#   1. syntax / ฟังก์ชันที่ใช้มีใน MicroPython ของ MaixPy v0.5.0 ไหม (วางไฟล์แล้ว REPL ไม่ฟ้อง error = ผ่านข้อนี้ · 🚨 ห้ามเขียนคำ T-r-a-c-e-b-a-c-k ในไฟล์ที่วาง: m1w_run.py หาคำนี้ในข้อความที่ REPL ทวนกลับ → เตือนผิด)
#   2. ผลตรงกับบนโน้ตบุ๊กไหม (ข้อเดียวกับใน selftest แบบย่อ · ทศนิยม float32 ของ K210 อาจต่างหลักท้าย)
#   3. ใช้เวลากี่ ms ต่อหน้าต่าง และกิน RAM เท่าไร
# ⚠️ เลขในโมเดลเป็นค่าสมมติ ไม่ใช่เกณฑ์จริง · ไม่ได้อ่าน/เขียนไฟล์โมเดลใน /flash (open_model เปิดอ่านอย่างเดียว)
# ต้องวาง evaluator.py ก่อนไฟล์นี้ (m1w_run.py วางตามลำดับที่ให้)

import gc
import math
import time

_B = 0.003
_SD = 0.2


def _model(**over):
    m = {'kind': 'level-z', 'version': 1, 'model_version': 'test-0',
         'features': ['rms_x', 'rms_y', 'rms_z'], 'log': [True, True, True],
         'levels': {'default': {'mean': [math.log(_B)] * 3, 'sd': [_SD] * 3}},
         'default_level': 'default',
         'z_feat': 3.0, 'vote_min': 2, 'hard_z': 20.0, 'k': 3, 'm': 4,
         'fs_hz': 1000.0, 'fs_tol': 0.02}
    for k in over:
        m[k] = over[k]
    return m


def _win(z=(0, 0, 0), **over):
    v = {'seq': 1, 'fs_hz': 1000.4, 'fifo_ovf': 0, 'dup': 0, 'temp_c': 30.0}
    names = ('rms_x', 'rms_y', 'rms_z')
    for i in range(3):
        v[names[i]] = _B * math.exp(z[i] * _SD)
    for k in over:
        v[k] = over[k]
    return v


_BAD = (5, 5, 0)


def check():
    ok = fail = 0
    res = []

    def expect(name, got, want):
        # want = dict ของคีย์ที่ต้องตรง (score เทียบแบบปัดเศษ)
        good = True
        for k in want:
            g = got.get(k)
            if k == 'score':
                good = good and g is not None and abs(g - want[k]) < 0.02
            else:
                good = good and g == want[k]
        res.append((name, good, got))
        return good

    ev = Evaluator(_model())
    expect('normal', ev.evaluate(_win()), {'verdict': 'normal', 'score': 0.0})
    expect('warn', ev.evaluate(_win(_BAD)), {'verdict': 'normal', 'severity': 'warn', 'score': 5.0})
    ev.evaluate(_win(_BAD))
    expect('alarm k=3', ev.evaluate(_win(_BAD)), {'verdict': 'unknown_anomaly', 'severity': 'alarm'})

    ev = Evaluator(_model())
    ev.evaluate(_win(_BAD)); ev.evaluate(_win(_BAD))
    expect('seq_break', ev.evaluate(_win(_BAD), True), {'verdict': 'normal'})

    ev = Evaluator(_model())
    expect('fifo', ev.evaluate(_win(fifo_ovf=1)), {'verdict': 'indeterminate', 'caveat': 'fifo_overflow'})
    expect('fs', ev.evaluate(_win(fs_hz=950.0)), {'verdict': 'indeterminate', 'caveat': 'fs_mismatch'})
    expect('bool', ev.evaluate(_win(rms_x=True, rms_y=True, rms_z=True)),
           {'caveat': 'no_usable_features'})
    expect('hard_z', ev.evaluate(_win((25, 0, 0))),
           {'verdict': 'unknown_anomaly', 'caveat': 'immediate_hard_threshold'})
    expect('nan', ev.evaluate(_win(rms_x=float('nan'), rms_y=float('inf'), rms_z=-1.0)),
           {'caveat': 'no_usable_features'})

    two = {'low': {'mean': [math.log(_B)] * 3, 'sd': [_SD] * 3},
           'high': {'mean': [math.log(_B * 10)] * 3, 'sd': [_SD] * 3}}
    ev = Evaluator(_model(levels=two, default_level=None))
    expect('level unknown', ev.evaluate(_win()), {'caveat': 'level_unknown'})

    expect('check_model bad', {'n': len(check_model(_model(k=9)))}, {'n': 1})
    expect('no model file', {'none': open_model('/flash/model.json') is None}, {'none': True})
    expect('invalid', Invalid('x').evaluate(_win()), {'caveat': 'model_invalid'})

    for name, good, got in res:
        print('  ok  ' if good else '  FAIL', name, got)
        if good:
            ok += 1
        else:
            fail += 1

    # เวลาและ RAM ต่อหน้าต่าง (3 ตัวชี้วัด · ตอนใช้จริงกับ ADXL345 จะเป็น 24 ตัว)
    ev = Evaluator(_model())
    w = _win((1, -1, 0.5))
    n = 500
    gc.collect()
    m0 = gc.mem_free()
    t0 = time.ticks_us()
    for _ in range(n):
        ev.evaluate(w)
    dt = time.ticks_diff(time.ticks_us(), t0)
    m1 = gc.mem_free()
    print('time_per_window_us', dt // n, '(3 features)')

    f24 = ['f%d' % i for i in range(24)]
    m24 = _model(features=f24, log=[True] * 24,
                 levels={'default': {'mean': [math.log(_B)] * 24, 'sd': [_SD] * 24}}, vote_min=3)
    ev24 = Evaluator(m24)
    w24 = {'fs_hz': 1000.0, 'fifo_ovf': 0}
    for f in f24:
        w24[f] = _B * 1.1
    t0 = time.ticks_us()
    for _ in range(n):
        ev24.evaluate(w24)
    dt24 = time.ticks_diff(time.ticks_us(), t0)
    print('time_per_window_us', dt24 // n, '(24 features)')
    print('heap_used_by_loop_bytes', m0 - m1, '(garbage, before gc)')
    gc.collect()
    print('mem_free_after', gc.mem_free())
    print('EVAL_SUMMARY ok', ok, 'fail', fail)
