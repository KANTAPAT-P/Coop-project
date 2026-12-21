"""ทดสอบตรรกะของ firmware/m1w/relay.py บนโน้ตบุ๊ก (CPython) โดยไม่ต้องมีบอร์ด

ใช้ Link ปลอมที่จำลองคำตอบของ bridge (OK / ERR offline / เงียบ / ERR json) และนาฬิกาปลอม
ที่ sleep แล้วเดินทันที — จึงทดสอบเน็ตหายสองชั่วโมงได้ในเสี้ยววินาที

รัน:  venv\\Scripts\\python.exe test_scripts\\m1w\\relay_selftest.py
ผ่าน = พิมพ์ ALL PASS · exit 0 · ล้มข้อไหน assert บอกตรงนั้น

ตรวจตัวทดสอบเองด้วย (บทเรียน check_docs: ตัวตรวจที่ไม่เคยจับอะไรได้ อันตรายกว่าตัวตรวจที่เตือนผิด):
  --mutate  แกล้งปิดการส่งซ้ำใน relay ชั่วคราว → ข้อทดสอบเน็ตหายต้องล้ม
"""
import json
import sys
import time
import types
from pathlib import Path

# --- ทำให้ CPython หน้าตาเหมือน MaixPy พอให้ relay.py รันได้ ---
sys.modules["ujson"] = json
CLOCK = [0]
time.ticks_ms = lambda: CLOCK[0]
time.ticks_diff = lambda a, b: a - b
time.ticks_add = lambda a, b: a + b
time.sleep_ms = lambda ms: CLOCK.__setitem__(0, CLOCK[0] + ms)

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "firmware" / "m1w"))
import relay  # noqa: E402

if "--mutate" in sys.argv:
    # แกล้งให้ relay ทิ้งข้อความที่ส่งไม่ได้แทนที่จะเก็บไว้ (= พฤติกรรมก่อนมี outbox)
    _orig = relay.Relay.flush

    def _no_retry(self):
        n = _orig(self)
        self.outbox = [it for it in self.outbox if it[3] == 0]
        return n
    relay.Relay.flush = _no_retry


class FakeLink:
    def __init__(self):
        self.mode = "ok"          # ok | offline | timeout | rejected
        self.delivered = []       # dict ที่ "ขึ้น ThingsBoard" ตามลำดับ
        self.attempts = 0
        self.n_sens_drop = 0
        self.last = []
        self.time_ms = 1_800_000_000_000

    def now_ms(self):
        return self.time_ms + CLOCK[0]

    def send_line(self, msg):
        self.attempts += 1
        CLOCK[0] += 5             # ส่งหนึ่งบรรทัดกินเวลานิดหนึ่ง
        if self.mode == "ok":
            self.delivered.append(json.loads(msg))
            return "ok"
        if self.mode == "rejected":
            self.mode = "ok"      # ปฏิเสธบรรทัดเดียวแล้วกลับปกติ
            return "rejected"
        return self.mode


def sens(seq, ts=None):
    v = {"seq": seq, "rms_x": 0.0028, "rms_y": 0.0027, "rms_z": 0.0041}
    obj = {"ts": ts, "values": v} if ts else v
    return json.dumps(obj).encode()


def tick(r, secs):
    # เดินเวลา secs วินาที โดยเรียก flush ทุก 20 ms แบบเดียวกับ run()
    end = CLOCK[0] + secs * 1000
    while CLOCK[0] < end:
        r.flush()
        CLOCK[0] += 20


def seqs(link):
    return [d["values"]["seq"] for d in link.delivered]


def fresh():
    CLOCK[0] = 0
    l = FakeLink()
    return l, relay.Relay(l)


def test_normal():
    l, r = fresh()
    for s in range(1, 4):
        r.handle(sens(s, ts=1000 * s))
        tick(r, 30)
    assert seqs(l) == [1, 2, 3], seqs(l)
    assert [d["ts"] for d in l.delivered] == [1000, 2000, 3000], "ts ของบอร์ดเขียวต้องไม่ถูกแทน"
    assert "m1w_rx" in l.delivered[0]["values"], "ข้อความแรกต้องมีสถานะ"
    assert "m1w_rx" not in l.delivered[1]["values"], "ไม่แนบสถานะทุกข้อความ (โควตา)"
    assert r.late == 0 and r.lost == 0 and not r.outbox


def test_outage_recovers_in_order():
    # จำลองพักเที่ยง: bridge ต่อ MQTT ไม่ได้ 20 ข้อความ และหายกลางอากาศ 3 ข้อความ (seq 15-17 ไม่มาถึง)
    l, r = fresh()
    r.handle(sens(1, ts=1))
    tick(r, 30)
    l.mode = "offline"
    for s in [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 18, 19, 20, 21]:
        r.handle(sens(s, ts=s))
        tick(r, 30)
    assert seqs(l) == [1], "ตอน offline ต้องไม่มีอะไรขึ้น"
    assert len(r.outbox) == 17
    l.mode = "ok"
    r.handle(sens(22, ts=22))
    tick(r, 30)
    want = [1] + [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 18, 19, 20, 21] + [22]
    assert seqs(l) == want, seqs(l)
    assert [d["ts"] for d in l.delivered[1:]] == want[1:], "ts ต้องเป็นของตอนวัด"
    assert r.late == 17, r.late
    last = l.delivered[-1]["values"]
    assert last.get("m1w_miss") == 3, "สถานะต้องไปถึงพร้อมข้อความใหม่สุด: %r" % last
    assert last.get("m1w_late") == 17, last
    assert not any("m1w_rx" in d["values"] for d in l.delivered[1:-1]), "สถานะไม่แนบกับข้อความเก่าที่ส่งซ้ำ"


def test_retry_paced():
    l, r = fresh()
    l.mode = "offline"
    r.handle(sens(1, ts=1))
    tick(r, 60)
    # RETRY_MS 5 s → ใน 60 s ลองราว 12-13 ครั้ง ไม่ใช่ทุก 20 ms (3,000 ครั้ง)
    assert 10 <= l.attempts <= 14, l.attempts


def test_timeout_is_retried():
    l, r = fresh()
    l.mode = "timeout"
    r.handle(sens(1, ts=1))
    tick(r, 10)
    l.mode = "ok"
    tick(r, 10)
    assert seqs(l) == [1] and r.late == 1


def test_rejected_dropped_not_retried():
    l, r = fresh()
    l.mode = "rejected"
    r.handle(sens(1, ts=1))
    r.handle(sens(2, ts=2))
    tick(r, 5)
    assert seqs(l) == [2], seqs(l)
    assert r.lost == 1


def test_outbox_overflow():
    l, r = fresh()
    keep = relay.OUTBOX_MAX
    relay.OUTBOX_MAX = 5
    try:
        l.mode = "offline"
        for s in range(1, 9):
            r.handle(sens(s, ts=s))
            tick(r, 30)
        assert len(r.outbox) == 5 and r.lost == 3
        l.mode = "ok"
        tick(r, 10)
        assert seqs(l) == [4, 5, 6, 7, 8], seqs(l)
        assert l.delivered[-1]["values"]["m1w_lost"] == 3
    finally:
        relay.OUTBOX_MAX = keep


def test_dup_not_forwarded():
    l, r = fresh()
    r.handle(sens(5, ts=5))
    r.handle(sens(5, ts=5))
    r.handle(sens(6, ts=6))
    tick(r, 5)
    assert seqs(l) == [5, 6] and r.dup == 1


def test_status_survives_failed_send():
    # สถานะที่ "ต้องส่ง" ห้ามถูกนับว่าส่งแล้วถ้าส่งไม่ถึง (ข้อบกพร่องเดิม)
    l, r = fresh()
    r.handle(sens(1, ts=1))
    tick(r, 5)
    r.handle(sens(5, ts=5))       # miss 3 → สถานะต้องส่ง
    l.mode = "offline"
    tick(r, 30)
    l.mode = "ok"
    tick(r, 10)
    assert l.delivered[-1]["values"].get("m1w_miss") == 3, l.delivered[-1]


def test_non_int_seq_is_bad_not_crash():
    # seq ที่ไม่ใช่จำนวนเต็ม (สตริง / ทศนิยม / true) ต้องนับ bad · ห้ามโยน TypeError
    # เพราะ exception หลุดถึง main.py → รีสตาร์ต relay → คิวที่ค้างใน RAM หายหมด
    l, r = fresh()
    r.handle(sens(1, ts=1))
    l.mode = "offline"
    r.handle(sens(2, ts=2))
    tick(r, 1)
    for bad_seq in ["3", 3.0, True]:
        assert r.handle(sens(bad_seq, ts=3)) is False, bad_seq
    assert r.bad == 3, r.bad
    assert [it[0] for it in r.outbox] == [1, 2], "คิวที่ค้างต้องอยู่ครบ"
    l.mode = "ok"
    r.handle(sens(3, ts=3))
    tick(r, 10)
    assert seqs(l) == [1, 2, 3], seqs(l)
    assert r.miss == 0, "seq เสียต้องไม่ทำให้นับหาย"


def test_no_ts_uses_m1w_time():
    l, r = fresh()
    r.handle(sens(1))             # บอร์ดเขียวยังไม่มีเวลา
    tick(r, 1)
    assert l.delivered[0]["ts"] >= l.time_ms


TESTS = [v for k, v in sorted(globals().items()) if k.startswith("test_")]

if __name__ == "__main__":
    failed = 0
    for t in TESTS:
        try:
            t()
            print("pass", t.__name__)
        except Exception as e:   # ไม่ใช่แค่ AssertionError: ข้อที่ crash ต้องไม่ทำให้ข้ออื่นไม่ได้รัน
            failed += 1
            print("FAIL", t.__name__, type(e).__name__, e)
    if "--mutate" in sys.argv:
        print("mutate: expected failures ->", "OK (caught)" if failed else "NOT CAUGHT")
        sys.exit(0 if failed else 1)
    print("ALL PASS" if not failed else "%d FAILED" % failed)
    sys.exit(1 if failed else 0)
