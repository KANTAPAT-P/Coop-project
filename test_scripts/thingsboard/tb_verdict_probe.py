"""ทดสอบ rule chain "PdM alarms" ส่วน verdict → alarm ด้วย verdict ปลอม — ไม่ต้องมีโมเดลจริง

ส่งเข้า device ทดลอง `verdict-test` (ไม่ใช่ fan01 · ไม่ใช่ bridge-01) ทีละข้อความ ห่างกัน --gap วินาที
token อ่านจาก TB_VERDICT_TOKEN (ตัวแปรสภาพแวดล้อม หรือบรรทัดใน secrets/thingsboard.env) · ไม่พิมพ์ token
🚨 อย่าใช้ token ของ bridge-01: ต่อซ้อนกับ bridge ตัวจริงด้วย token เดียวกันอาจทำให้ bridge หลุด

ลำดับและสิ่งที่ควรเห็นใน Alarms (เวลาแต่ละขั้นพิมพ์ออกมา จดเทียบได้)
    1 normal                      → ไม่มี alarm
    2 normal + severity warn      → ไม่มี alarm (หน้าต่างเดียว ยังไม่ผ่านด่าน)
    3 unknown_anomaly score 5.2   → alarm "Vibration anomaly" Critical ขึ้น · details max_score 5.2
    4 unknown_anomaly score 7.9   → alarm เดิม (ไม่ใช่ตัวใหม่) · details max_score 7.9 · last_worst rms_y
    5 unknown_anomaly score 6.1   → max_score ยัง 7.9 (ไม่ลดลง) · last_score 6.1
    6 indeterminate               → alarm ยังค้าง (indeterminate ไม่ clear)
    7 ไม่มีคีย์ verdict (rms เฉยๆ)  → alarm ยังค้าง (หยุดที่ Has verdict?)
    8 normal                      → alarm clear เอง

โควตา: 8 ข้อความ × ≤ 5 คีย์ = ไม่ถึง 40 data points
หลังทดลอง: ลบ device verdict-test ได้ (แผน Free จำกัด 5 device)

ใช้
    venv\\Scripts\\python.exe test_scripts\\thingsboard\\tb_verdict_probe.py --dry-run
    venv\\Scripts\\python.exe test_scripts\\thingsboard\\tb_verdict_probe.py            # ห่างกัน 20 s ≈ 2.5 นาที
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path

DEFAULT_HOST = "mqtt.eu.thingsboard.cloud"
SECRETS_FILE = Path("secrets") / "thingsboard.env"
TOPIC = "v1/devices/me/telemetry"

# (ป้าย, values) — ค่าเลียนแบบสิ่งที่ evaluator.py ส่งจริง (คีย์ที่เป็น info ไม่ส่ง)
STEPS = [
    ("1 normal", {"verdict": "normal", "score": 0.8}),
    ("2 normal/warn", {"verdict": "normal", "severity": "warn", "score": 4.1, "worst": "rms_x"}),
    ("3 unknown_anomaly 5.2", {"verdict": "unknown_anomaly", "severity": "alarm", "score": 5.2, "worst": "rms_x"}),
    ("4 unknown_anomaly 7.9", {"verdict": "unknown_anomaly", "severity": "alarm", "score": 7.9, "worst": "rms_y"}),
    ("5 unknown_anomaly 6.1", {"verdict": "unknown_anomaly", "severity": "alarm", "score": 6.1, "worst": "rms_y"}),
    ("6 indeterminate", {"verdict": "indeterminate", "caveat": "fifo_overflow"}),
    ("7 no verdict", {"rms_x": 0.003}),
    ("8 normal", {"verdict": "normal", "score": 0.9}),
]
EXPECT = {
    "1": "ไม่มี alarm", "2": "ไม่มี alarm", "3": "alarm ขึ้น · max_score 5.2",
    "4": "alarm เดิม · max_score 7.9 · last_worst rms_y", "5": "max_score ยัง 7.9 · last_score 6.1",
    "6": "alarm ยังค้าง", "7": "alarm ยังค้าง", "8": "alarm clear",
}


def repo_root() -> Path:
    p = Path(__file__).resolve()
    for parent in p.parents:
        if (parent / "config.yaml").exists():
            return parent
    return Path.cwd()


def read_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def now() -> str:
    return time.strftime("%H:%M:%S")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", default=None)
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--gap", type=float, default=20.0, help="วินาทีระหว่างข้อความ (ให้ดูหน้า Alarms ทัน)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if not 2 <= args.gap <= 120:
        ap.error("--gap 2–120 วินาที")

    file_vals = read_env_file(repo_root() / SECRETS_FILE)
    host = args.host or os.environ.get("TB_HOST") or file_vals.get("TB_HOST") or DEFAULT_HOST
    token = os.environ.get("TB_VERDICT_TOKEN") or file_vals.get("TB_VERDICT_TOKEN")

    if args.dry_run:
        for label, v in STEPS:
            print(f"{label:24s} {json.dumps(v)}  → {EXPECT[label[0]]}")
        print(f"token: {'พบ' if token else 'ยังไม่มี'} (dry-run ไม่ได้ใช้)")
        return 0
    if not token:
        print(f"❌ ไม่พบ TB_VERDICT_TOKEN · เพิ่มบรรทัด TB_VERDICT_TOKEN=<token ของ verdict-test> ใน {SECRETS_FILE.as_posix()}")
        return 2
    if token in (file_vals.get("TB_TOKEN"), file_vals.get("TB_GW_TOKEN")):
        print("❌ TB_VERDICT_TOKEN ซ้ำกับ token ของ device อื่นในไฟล์ · ใช้ token ของ verdict-test เท่านั้น")
        return 2

    import paho.mqtt.client as mqtt

    connected = threading.Event()
    state = {"rc": None, "acked": 0, "sent": 0}

    def on_connect(_c, _u, _f, rc, _p):
        state["rc"] = rc
        connected.set()

    def on_publish(*_a, **_k):
        state["acked"] += 1

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"pdm-verdictprobe-{os.getpid()}")
    client.username_pw_set(token)
    client.on_connect = on_connect
    client.on_publish = on_publish
    try:
        client.connect(host, args.port, keepalive=30)
    except OSError as e:
        print(f"❌ ต่อ {host}:{args.port} ไม่ได้: {e}")
        return 3
    client.loop_start()
    if not connected.wait(15) or getattr(state["rc"], "is_failure", False):
        print(f"❌ ต่อไม่ติด / broker ปฏิเสธ: {state['rc']}")
        client.loop_stop()
        return 4
    print(f"{now()}  ✅ ต่อติด {host} · ส่ง {len(STEPS)} ข้อความ ห่างกัน {args.gap:.0f} s")

    try:
        for i, (label, v) in enumerate(STEPS):
            info = client.publish(TOPIC, json.dumps({"ts": int(time.time() * 1000), "values": v}), qos=1)
            state["sent"] += 1
            ok = "" if info.rc == mqtt.MQTT_ERR_SUCCESS else f"  ⚠️ rc={info.rc}"
            print(f"{now()}  {label:24s} ควรเห็น: {EXPECT[label[0]]}{ok}")
            if i < len(STEPS) - 1:
                time.sleep(args.gap)
    except KeyboardInterrupt:
        print(f"{now()}  หยุดกลางทาง (Ctrl+C)")

    deadline = time.time() + 15
    while state["acked"] < state["sent"] and time.time() < deadline:
        time.sleep(0.05)
    client.loop_stop()
    client.disconnect()
    print(f"{now()}  ส่ง {state['sent']} · broker ตอบรับ {state['acked']}"
          + ("" if state["acked"] >= state["sent"] else "  ❌ ไม่ครบ"))
    return 0 if state["acked"] >= state["sent"] else 5


if __name__ == "__main__":
    sys.exit(main())
