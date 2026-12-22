"""ทดสอบ firmware/m1w/evaluator.py บนโน้ตบุ๊ก (CPython) โดยไม่ต้องมีบอร์ด

รัน:  venv\\Scripts\\python.exe test_scripts\\m1w\\evaluator_selftest.py
ผ่าน = ALL PASS · exit 0

ตรวจสองทาง (บทเรียน check_docs: ตัวตรวจที่ไม่เคยจับอะไรได้ อันตรายกว่าตัวตรวจที่เตือนผิด)
  1. ของจริงต้องผ่านทุกข้อ
  2. --mutate: แกล้งแก้ evaluator.py ทีละจุด (ในหน่วยความจำ ไม่แตะไฟล์) → ทุกแบบต้องทำให้ล้มอย่างน้อยหนึ่งข้อ
     และยืนยันว่าข้อความที่จะแก้มีอยู่จริงในซอร์ส (บทเรียน sed ที่ไม่ match แล้วผล "ผ่าน")

⚠️ ทดสอบตรรกะเท่านั้น · ⬜ ยังไม่ได้รันบน MaixPy จริง (syntax ของ MicroPython ~1.11 · ความเร็ว · RAM)
⚠️ ค่าในโมเดลทดสอบเป็นเลขสมมติ ไม่ใช่เกณฑ์จริง
"""
import contextlib
import io
import json
import math
import random
import sys
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "firmware" / "m1w" / "evaluator.py"

# --- ให้ CPython หน้าตาเหมือน MaixPy พอให้ relay.py import ได้ ---
sys.modules["ujson"] = json
CLOCK = [0]
time.ticks_ms = lambda: CLOCK[0]
time.ticks_diff = lambda a, b: a - b
time.ticks_add = lambda a, b: a + b
time.sleep_ms = lambda ms: CLOCK.__setitem__(0, CLOCK[0] + ms)
sys.path.insert(0, str(ROOT / "firmware" / "m1w"))
sys.path.insert(0, str(ROOT))

BASE = 0.003   # g · ระดับพื้นของ MPU6050 บนโต๊ะ (CLAUDE.md) · เลขสมมติสำหรับทดสอบ
SD = 0.2       # sd บนค่า log


def model(**over):
    m = {"kind": "level-z", "version": 1, "model_version": "test-0",
         "features": ["rms_x", "rms_y", "rms_z"], "log": [True, True, True],
         "levels": {"default": {"mean": [math.log(BASE)] * 3, "sd": [SD] * 3}},
         "default_level": "default",
         "z_feat": 3.0, "vote_min": 2, "hard_z": 20.0, "k": 3, "m": 4,
         "fs_hz": 1000.0, "fs_tol": 0.02}
    m.update(over)
    return m


def win(z=(0, 0, 0), **over):
    # หน้าต่างที่ z ของแต่ละแกนเท่ากับที่สั่ง (บนสเกล log)
    v = {"seq": 1, "fs_hz": 1000.4, "fifo_ovf": 0, "dup": 0, "temp_c": 30.0}
    for name, zz in zip(("rms_x", "rms_y", "rms_z"), z):
        v[name] = BASE * math.exp(zz * SD)
    v.update(over)
    return v


BAD = (5, 5, 0)    # สองแกน |z| = 5 > 3 → โหวตครบ vote_min = 2
ONE = (5, 0, 0)    # แกนเดียว → ไม่ครบโหวต


def load(src_text):
    mod = types.ModuleType("evaluator")
    exec(compile(src_text, str(SRC), "exec"), mod.__dict__)
    return mod


# ------------------------------------------------------------------ tests

def t_normal(E):
    ev = E.Evaluator(model())
    out = ev.evaluate(win())
    assert out == {"verdict": "normal", "score": 0.0}, out
    assert "severity" not in out          # info ไม่ส่ง (ประหยัดโควตา)


def t_single_window_warn(E):
    ev = E.Evaluator(model())
    out = ev.evaluate(win(BAD))
    assert out["verdict"] == "normal" and out["severity"] == "warn", out
    assert out["worst"] in ("rms_x", "rms_y") and abs(out["score"] - 5) < 0.01, out


def t_one_axis_no_vote(E):
    ev = E.Evaluator(model())
    for _ in range(10):
        out = ev.evaluate(win(ONE))
    assert out["verdict"] == "normal" and "severity" not in out, out


def t_k_in_m(E):
    ev = E.Evaluator(model())   # k = 3
    got = [ev.evaluate(win(BAD))["verdict"] for _ in range(3)]
    assert got == ["normal", "normal", "unknown_anomaly"], got
    out = ev.evaluate(win(BAD))
    assert out["severity"] == "alarm" and "caveat" not in out, out


def t_k_in_m_with_gap(E):
    # 3 ใน 4: ผิด ผิด ปกติ ผิด → เตือนที่ตัวที่สี่
    ev = E.Evaluator(model())
    seq = [BAD, BAD, (0, 0, 0), BAD]
    got = [ev.evaluate(win(z))["verdict"] for z in seq]
    assert got == ["normal"] * 3 + ["unknown_anomaly"], got


def t_seq_break_resets(E):
    ev = E.Evaluator(model())
    ev.evaluate(win(BAD)); ev.evaluate(win(BAD))
    out = ev.evaluate(win(BAD), seq_break=True)   # หน้าต่างหายระหว่างทาง = ไม่รู้ ไม่ใช่ต่อเนื่อง
    assert out["verdict"] == "normal", out
    assert ev.evaluate(win(BAD))["verdict"] == "normal"
    assert ev.evaluate(win(BAD))["verdict"] == "unknown_anomaly"


def t_fifo_overflow(E):
    ev = E.Evaluator(model())
    out = ev.evaluate(win(fifo_ovf=1))
    assert out == {"verdict": "indeterminate", "caveat": "fifo_overflow"}, out
    out = ev.evaluate(win())
    del_ = dict(win()); del_.pop("fifo_ovf")
    assert ev.evaluate(del_)["caveat"] == "fifo_overflow"    # ไม่มีคีย์ = ไม่รู้


def t_indeterminate_resets(E):
    ev = E.Evaluator(model())
    ev.evaluate(win(BAD)); ev.evaluate(win(BAD))
    ev.evaluate(win(BAD, fifo_ovf=2))              # ตรวจไม่ได้ ไม่โหวต และตัดลำดับ
    assert ev.evaluate(win(BAD))["verdict"] == "normal"


def t_fs_mismatch(E):
    ev = E.Evaluator(model())
    for fs in (950.0, 1030.0, None, "1000", float("nan"), True):
        v = win(); v["fs_hz"] = fs
        if fs is None:
            v.pop("fs_hz")
        out = ev.evaluate(v)
        assert out == {"verdict": "indeterminate", "severity": "warn",
                       "caveat": "fs_mismatch"}, (fs, out)
    assert ev.evaluate(win(fs_hz=1015.0))["verdict"] == "normal"   # ภายใน 2%


def t_level(E):
    two = {"low": {"mean": [math.log(BASE)] * 3, "sd": [SD] * 3},
           "high": {"mean": [math.log(BASE * 10)] * 3, "sd": [SD] * 3}}
    ev = E.Evaluator(model(levels=two, default_level=None))
    # ไม่บอกระดับ → ห้ามเดาว่าใกล้ระดับไหน
    assert ev.evaluate(win())["caveat"] == "level_unknown"
    assert ev.evaluate(win(level="mid"))["caveat"] == "level_unknown"
    # ค่าเท่าระดับ high แต่เครื่องเปิด low → ต้องผิดปกติ (กับดัก "อยู่ในขอบเขตใดสักอัน")
    hi = win(); hi["level"] = "low"
    for k in ("rms_x", "rms_y", "rms_z"):
        hi[k] = BASE * 10
    assert ev.evaluate(hi)["severity"] == "warn"
    # เปลี่ยนระดับ → ล้างด่าน
    ev2 = E.Evaluator(model(levels=two, default_level=None))
    ev2.evaluate(win(BAD, level="low")); ev2.evaluate(win(BAD, level="low"))
    hb = win(level="high")
    for k in ("rms_x", "rms_y"):
        hb[k] = BASE * 10 * math.exp(5 * SD)
    assert ev2.evaluate(hb)["verdict"] == "normal"


def t_bad_values(E):
    ev = E.Evaluator(model())
    v = win()
    v.update(rms_x=True, rms_y="0.003", rms_z=float("inf"))
    assert ev.evaluate(v)["caveat"] == "no_usable_features"
    v = win(); v.update(rms_x=0.0, rms_y=-1.0, rms_z=None)     # log ของ ≤ 0 ใช้ไม่ได้
    assert ev.evaluate(v)["caveat"] == "no_usable_features"
    v = win(); v.pop("rms_x"); v.pop("rms_y")                  # เหลือแกนเดียว ยังประเมินได้
    assert ev.evaluate(v)["verdict"] == "normal"


def t_hard_z(E):
    ev = E.Evaluator(model())
    out = ev.evaluate(win((25, 0, 0)))      # แกนเดียวก็พอ ถ้าเกิน hard_z
    assert out["verdict"] == "unknown_anomaly" and out["caveat"] == "immediate_hard_threshold", out
    ev = E.Evaluator(model(hard_z=None))
    assert ev.evaluate(win((25, 0, 0)))["verdict"] == "normal"


def t_keys_route_to_child(E):
    # คีย์ที่ขึ้นต้น m1w_ จะถูก bridge ส่งไป bridge-01 แทน fan01 (route.c) → ห้าม
    ev = E.Evaluator(model())
    outs = [ev.evaluate(win(z)) for z in (BAD, BAD, BAD, (0, 0, 0), (25, 0, 0))]
    outs += [ev.evaluate(win(fifo_ovf=1)), E.Invalid("x").evaluate(win())]
    for o in outs:
        assert o["verdict"] in E.VERDICTS, o
        assert o["verdict"] != "fault", o            # ยังไม่มีชั้น 2
        for k, v in o.items():
            assert not k.startswith("m1w_"), k
            assert type(v) in (str, int, float), (k, v)   # ThingsBoard รับค่าเดี่ยว


def t_check_model(E):
    assert E.check_model(model()) == []
    bad = [
        dict(kind="x"), dict(version=2), dict(model_version=""),
        dict(features=[]), dict(features=["rms_x", "m1w_rx", "rms_z"]), dict(log=[True]),
        dict(levels={}), dict(levels={"default": {"mean": [0, 0, 0], "sd": [1, 0, 1]}}),
        dict(levels={"default": {"mean": [0, 0], "sd": [1, 1, 1]}}),
        dict(levels={"default": {"mean": [0, float("nan"), 0], "sd": [1, 1, 1]}}),
        dict(default_level="nope"),
        dict(levels={"a": {"mean": [0] * 3, "sd": [1] * 3}, "b": {"mean": [0] * 3, "sd": [1] * 3}},
             default_level="a"),
        dict(k=5, m=4), dict(k=0), dict(k=2.0), dict(vote_min=4), dict(vote_min=0),
        dict(z_feat=0), dict(hard_z=-1), dict(fs_hz=0), dict(fs_tol=0.7),
    ]
    for over in bad:
        assert E.check_model(model(**over)), over
        try:
            E.Evaluator(model(**over))
        except ValueError:
            pass
        else:
            raise AssertionError("Evaluator accepted %r" % over)


def t_open_model(E, tmp=Path(__file__).with_name("_eval_selftest_model.json")):
    try:
        assert E.open_model(str(tmp) + ".missing") is None       # ไม่มีไฟล์ = ปิด
        tmp.write_text(json.dumps(model()), encoding="utf-8")
        assert E.open_model(str(tmp)).version() == "test-0"
        tmp.write_text(json.dumps(model(k=9)), encoding="utf-8")
        inv = E.open_model(str(tmp))                                # เสีย = ส่งเสียง ไม่ crash
        assert inv.version() == "invalid"
        assert inv.evaluate(win())["caveat"] == "model_invalid"
        tmp.write_text("{not json", encoding="utf-8")
        assert E.open_model(str(tmp)).version() == "invalid"
    finally:
        if tmp.exists():
            tmp.unlink()


def t_gate_matches_detector(E):
    # ด่านต้องเหมือน AlarmGate ที่ใช้กับ MAFAULDA ทุกค่า บนลำดับสุ่ม 2,000 ชุด
    from src.models.detector import AlarmGate
    rnd = random.Random(7)
    for _ in range(2000):
        m = rnd.randint(1, 8); k = rnd.randint(1, m)
        hz = rnd.choice([None, 5.0, 20.0])
        a, b = AlarmGate(k, m, hard_z=hz), E.Gate(k, m, hard_z=hz)
        for _ in range(rnd.randint(1, 30)):
            if rnd.random() < 0.05:
                a.reset(); b.reset()
            an = rnd.random() < 0.4
            z = rnd.uniform(0, 25)
            ra, rb = a.update(an, z), b.update(an, z)
            assert ra == rb, (k, m, hz, ra, rb)


def t_relay_integration(E):
    # relay.py ต้อง (1) ไม่ส่งหน้าต่างซ้ำเข้าตัวประเมิน (2) บอก seq_break เมื่อ seq กระโดด/ถอย
    import relay

    class FakeLink:
        n_sens_drop = 0
        last = []

        def __init__(self):
            self.lines = []

        def now_ms(self):
            return 1_800_000_000_000 + CLOCK[0]

        def send_line(self, msg):
            self.lines.append(json.loads(msg))
            return "ok"

    def pay(seq, z):
        return json.dumps(win(z, seq=seq)).encode()

    ln = FakeLink()
    r = relay.Relay(ln, E.Evaluator(model()))
    for s in (1, 2, 2, 2):              # 2 มาซ้ำสองครั้ง (ESP-NOW ส่งซ้ำ) → ต้องโหวตแค่ 2 ครั้ง
        r.handle(pay(s, BAD))
    r.flush()
    vs = [(l.get("values", l))["verdict"] for l in ln.lines]
    assert vs == ["normal", "normal"], vs
    r.handle(pay(5, BAD))               # 3, 4 หาย → ล้างด่าน ไม่ใช่โหวตที่ 3
    r.flush()
    assert (ln.lines[-1].get("values", ln.lines[-1]))["verdict"] == "normal", ln.lines[-1]
    r.handle(pay(6, BAD)); r.handle(pay(7, BAD)); r.flush()
    last = ln.lines[-1].get("values", ln.lines[-1])
    assert last["verdict"] == "unknown_anomaly", last
    # สถานะบอกเวอร์ชันโมเดล (ไป bridge-01 เพราะขึ้นต้น m1w_)
    st = [l.get("values", l) for l in ln.lines if "m1w_model" in l.get("values", l)]
    assert st and st[0]["m1w_model"] == "test-0" and st[0]["m1w_eval_err"] == 0, st

    # ไม่มีโมเดล = ไม่มีคีย์ใหม่เลย (พฤติกรรมเดิม)
    ln2 = FakeLink()
    r2 = relay.Relay(ln2, None)
    r2.handle(pay(1, BAD)); r2.flush()
    assert "verdict" not in ln2.lines[0].get("values", ln2.lines[0]), ln2.lines[0]

    # ตัวประเมินโยน exception → ข้อมูลยังไหล + indeterminate + นับ
    class Boom:
        def evaluate(self, *_):
            raise RuntimeError("boom")

        def version(self):
            return "boom"
    ln3 = FakeLink()
    r3 = relay.Relay(ln3, Boom())
    r3.handle(pay(1, BAD)); r3.flush()
    v = ln3.lines[0].get("values", ln3.lines[0])
    assert v["verdict"] == "indeterminate" and v["caveat"] == "evaluator_error", v
    assert v["m1w_eval_err"] == 1 and "rms_x" in v, v


TESTS = [v for k, v in sorted(globals().items()) if k.startswith("t_")]

# แต่ละแบบต้องทำให้ล้มอย่างน้อยหนึ่งข้อ
MUTATIONS = [
    ("seq_break ถูกเพิกเฉย", "        if seq_break:\n            self._reset()", "        if False:\n            self._reset()"),
    ("indeterminate ไม่ล้างด่าน", "        self._reset()\n        return self._out('indeterminate'", "        return self._out('indeterminate'"),
    ("เปลี่ยนระดับไม่ล้างด่าน", "if self.level is not None and lv != self.level:", "if False:"),
    ("ไม่ตรวจ FIFO", "if not _is_num(ovf) or ovf != 0:", "if False:"),
    ("ไม่ตรวจ fs", "if not _is_num(fs) or not _finite(fs) or abs(fs - fs0)", "if False and abs(fs - fs0)"),
    ("โหวต >= กลายเป็น >", "anomaly = n_exceed >= self.m['vote_min']", "anomaly = n_exceed > self.m['vote_min']"),
    ("ด่าน >= กลายเป็น >", "'alarm': votes >= self.k or immediate", "'alarm': votes > self.k or immediate"),
    ("ยอมให้หลายระดับมีค่าปริยาย", "elif len(levels) != 1:", "elif False:"),
    ("ยอม True เป็นตัวเลข", "return type(v) in (int, float)", "return isinstance(v, (int, float))"),
    ("ไม่ log", "            if self.log[i]:\n", "            if False:\n"),
    ("ไม่ตรวจชื่อ m1w_", "if not isinstance(f, str) or f.startswith('m1w_'):", "if not isinstance(f, str):"),
    ("โมเดลเสียแล้ว crash", "        return Invalid(str(e))", "        raise"),
]


def run(E, quiet=False):
    fails = []
    for t in TESTS:
        try:
            with contextlib.redirect_stdout(io.StringIO()):   # print ของ relay/evaluator ไม่ปนผล
                t(E)
            if not quiet:
                print("  ok  ", t.__name__)
        except Exception as e:   # noqa: BLE001 — รวมผลทุกข้อ
            fails.append(t.__name__)
            if not quiet:
                print("  FAIL", t.__name__, "->", repr(e)[:200])
    return fails


def main():
    src = SRC.read_text(encoding="utf-8")
    if "--mutate" in sys.argv:
        alive = []
        for name, old, new in MUTATIONS:
            assert src.count(old) == 1, "mutation ไม่ match ซอร์ส: " + name
            fails = run(load(src.replace(old, new)), quiet=True)
            print("  %-28s -> %s" % (name, ("caught by " + ", ".join(fails)) if fails else "NOT CAUGHT"))
            if not fails:
                alive.append(name)
        print("MUTATIONS", len(MUTATIONS) - len(alive), "/", len(MUTATIONS), "caught")
        sys.exit(1 if alive else 0)
    fails = run(load(src))
    print("ALL PASS" if not fails else "FAILED %d / %d" % (len(fails), len(TESTS)), "(%d tests)" % len(TESTS))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
