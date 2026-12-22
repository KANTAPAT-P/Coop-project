"""ทดลอง Gateway API ของ ThingsBoard จากโน้ตบุ๊ก — ก่อนแก้เฟิร์มแวร์ bridge

คำถามที่เอกสารไม่ตอบ (อ่าน 2026-12-22 · CLAUDE.md หัวข้อ 2 ThingsBoard):
    1. activity ของ device ลูก นับ keepalive / telemetry ของ gateway เองด้วยไหม
       ← ถ้านับ แผน "แยก bridge-01 กับ fan01" จับข้อมูลการสั่นหยุดไม่ได้เหมือนเดิม
    2. ส่ง telemetry ถึงชื่อ device ที่ยังไม่มี โดยไม่ส่ง v1/gateway/connect ก่อน → สร้างให้ไหม
    3. v1/gateway/disconnect ทำให้ device ลูก inactive ทันทีไหม

ใช้ device ทดลองแยก (สร้างเองใน ThingsBoard · ติ๊ก Is gateway) ไม่แตะ fan01-test
token อ่านจาก TB_GW_TOKEN (ตัวแปรสภาพแวดล้อม หรือบรรทัด TB_GW_TOKEN=... ใน secrets/thingsboard.env)
สคริปต์ไม่พิมพ์ token

ลำดับ (เวลาทุกขั้นพิมพ์ออกมา ให้จดเทียบกับคอลัมน์ State ใน Devices)
    ขั้น 1  connect ลูก A (gwtest-a) แล้วส่ง telemetry ให้ A ทุก 30 s  --child-count ครั้ง
            + ส่ง telemetry ให้ลูก B (gwtest-b) ครั้งเดียว โดยไม่ connect   ← คำถาม 2
            ระหว่างนี้ไปตั้ง inactivityTimeout = 120000 ที่ gwtest-a
    ขั้น 2  หยุดส่งให้ A แต่ต่อค้างไว้ · gateway ส่งค่าของตัวเองทุก 60 s  --hold นาที ← คำถาม 1
            ถ้า A เปลี่ยนเป็น Inactive ราว 2–3 นาทีหลังข้อความสุดท้ายของ A = activity ของลูกแยกจาก gateway ✅
    ขั้น 3  (--disconnect) ส่ง v1/gateway/disconnect ของ A แล้วรอ 60 s           ← คำถาม 3

โควตา: ~ (child-count × 2) + 1 + hold data points = ไม่ถึง 30 จุด
หลังทดลอง: ลบ device ทดลองทั้งสามตัวได้ (แผน Free จำกัด 5 device)

ใช้
    python test_scripts/thingsboard/tb_gateway_probe.py --dry-run
    python test_scripts/thingsboard/tb_gateway_probe.py                 # 4 ครั้ง × 30 s แล้วค้าง 6 นาที
    python test_scripts/thingsboard/tb_gateway_probe.py --disconnect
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
CHILD_A = "gwtest-a"
CHILD_B = "gwtest-b"
KEEPALIVE_S = 30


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


def ms() -> int:
    return int(time.time() * 1000)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", default=None)
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--child-count", type=int, default=4, help="จำนวนข้อความถึงลูก A (ทุก 30 s)")
    ap.add_argument("--hold", type=float, default=6.0, help="นาทีที่ต่อค้างไว้หลังหยุดส่งให้ A")
    ap.add_argument("--disconnect", action="store_true", help="ส่ง v1/gateway/disconnect ของ A ตอนท้าย")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if not 1 <= args.child_count <= 20 or not 0 <= args.hold <= 20:
        ap.error("--child-count 1–20 · --hold 0–20 นาที (กันโควตา)")

    file_vals = read_env_file(repo_root() / SECRETS_FILE)
    host = args.host or os.environ.get("TB_HOST") or file_vals.get("TB_HOST") or DEFAULT_HOST
    token = os.environ.get("TB_GW_TOKEN") or file_vals.get("TB_GW_TOKEN")

    def child_msg(seq: int) -> dict:
        return {CHILD_A: [{"ts": ms(), "values": {"probe_seq": seq}}]}

    print(f"host {host}:{args.port} · ลูก A {args.child_count} ครั้ง ทุก 30 s · ค้าง {args.hold} นาที"
          f" · disconnect {'ใช่' if args.disconnect else 'ไม่'}")
    if args.dry_run:
        print("v1/gateway/connect   ", json.dumps({"device": CHILD_A, "type": "default"}))
        print("v1/gateway/telemetry ", json.dumps(child_msg(1)))
        print("v1/gateway/telemetry ", json.dumps({CHILD_B: [{"ts": ms(), "values": {"probe_seq": 1}}]}))
        print("v1/devices/me/telemetry", json.dumps({"ts": ms(), "values": {"gw_probe_seq": 1}}))
        print(f"token: {'พบ' if token else 'ยังไม่มี'} (dry-run ไม่ได้ใช้)")
        return 0
    if not token:
        print("❌ ไม่พบ TB_GW_TOKEN\n"
              f"   เพิ่มบรรทัด TB_GW_TOKEN=<token ของ device ทดลองที่ติ๊ก Is gateway> ใน {SECRETS_FILE.as_posix()}\n"
              "   (อย่าใช้ token ของ fan01-test)")
        return 2

    import paho.mqtt.client as mqtt

    connected = threading.Event()
    state = {"rc": None, "acked": 0, "sent": 0}

    def on_connect(_c, _u, _f, rc, _p):
        state["rc"] = rc
        connected.set()

    def on_publish(*_a, **_k):
        state["acked"] += 1

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"pdm-gwprobe-{os.getpid()}")
    client.username_pw_set(token)
    client.on_connect = on_connect
    client.on_publish = on_publish
    try:
        client.connect(host, args.port, keepalive=KEEPALIVE_S)
    except OSError as e:
        print(f"❌ ต่อ {host}:{args.port} ไม่ได้: {e}")
        return 3
    client.loop_start()
    if not connected.wait(15) or getattr(state["rc"], "is_failure", False):
        print(f"❌ ต่อไม่ติด / broker ปฏิเสธ: {state['rc']}")
        client.loop_stop()
        return 4

    def pub(topic: str, payload: dict, label: str) -> None:
        info = client.publish(topic, json.dumps(payload), qos=1)
        state["sent"] += 1
        ok = "" if info.rc == mqtt.MQTT_ERR_SUCCESS else f"  ⚠️ rc={info.rc}"
        print(f"{now()}  {label}{ok}")

    print(f"{now()}  ✅ ต่อติด (keepalive {KEEPALIVE_S} s)")
    try:
        # ขั้น 1
        pub("v1/gateway/connect", {"device": CHILD_A, "type": "default"}, f"connect {CHILD_A}")
        time.sleep(2)
        pub("v1/gateway/telemetry", {CHILD_B: [{"ts": ms(), "values": {"probe_seq": 1}}]},
            f"telemetry {CHILD_B} (ไม่ได้ connect) ← ดูว่ามี device {CHILD_B} โผล่ไหม")
        for seq in range(1, args.child_count + 1):
            pub("v1/gateway/telemetry", child_msg(seq), f"telemetry {CHILD_A} probe_seq={seq}")
            if seq < args.child_count:
                time.sleep(30)
        print(f"{now()}  ⏱️ ข้อความสุดท้ายของ {CHILD_A} — จดเวลานี้ไว้ · จากนี้ส่งแค่ค่าของ gateway เอง")

        # ขั้น 2
        end = time.time() + args.hold * 60
        gseq = 0
        while time.time() < end:
            gseq += 1
            pub("v1/devices/me/telemetry", {"ts": ms(), "values": {"gw_probe_seq": gseq}},
                f"gateway เอง gw_probe_seq={gseq}  (ดู State ของ {CHILD_A})")
            time.sleep(min(60, max(0.0, end - time.time())))

        # ขั้น 3
        if args.disconnect:
            pub("v1/gateway/disconnect", {"device": CHILD_A}, f"disconnect {CHILD_A} ← ดูว่า State เปลี่ยนทันทีไหม")
            time.sleep(60)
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
