"""ส่งค่าปลอมเข้า ThingsBoard ทาง MQTT — PoC ขั้น 0

เป้าหมายของขั้นนี้คือพิสูจน์ว่า **device · access token · dashboard** ใช้ได้
โดยยังไม่มี ESP32 มาเกี่ยว ถ้าขั้นนี้ผ่าน แล้วขั้น 1 (ESP32 ส่งเอง) ไม่ขึ้น
ก็รู้ทันทีว่าปัญหาอยู่ฝั่ง ESP32 (CLAUDE.md หัวข้อ 7 "แบ่ง PoC เป็นขั้น")

ค่าที่ส่ง (5 key ต่อข้อความ)
    rms_x · rms_y · rms_z   หน่วย g  ปลอมรอบค่ากลาง + noise ~5%
    temp_c                  องศา    ปลอม ~30 °C
    seq                     ลำดับข้อความ 1, 2, 3 ... → ไว้นับฝั่ง dashboard ว่าได้ครบไหม

`--anomaly-from N` ทำให้ rms_x สูงขึ้น 3 เท่าตั้งแต่ข้อความที่ N (เลียนแบบ imbalance
ที่ดันการสั่นแนวรัศมี) เพื่อดูว่ากราฟ/alarm บน dashboard ขยับตามไหม

access token อ่านจาก (ตามลำดับ)
    1. ตัวแปรสภาพแวดล้อม TB_TOKEN
    2. ไฟล์ secrets/thingsboard.env (บรรทัด TB_TOKEN=... · ไม่ขึ้น git)
host อ่านจาก --host หรือ TB_HOST (ค่าเริ่มต้น mqtt.eu.thingsboard.cloud = region EU ของบัญชีเรา)
⚠️ ยืนยัน host กับปุ่ม "Check connectivity" ในหน้า device ของ ThingsBoard

🚨 **โควตาแผน Free 1M data points/เดือน** ค่าเริ่มต้น 20 ข้อความ × 5 key = 100 จุด
ห้ามตั้ง --count สูงๆ แล้วปล่อยทิ้งไว้

กับดักที่สคริปต์นี้จัดการให้ (บทเรียนจาก simulate.py · CLAUDE.md "QoS 1 ไม่ได้แปลว่าข้อมูลไม่หาย")
    - รอให้ต่อติดจริงก่อนส่ง · token ผิด = บอกชัดๆ ไม่ใช่เงียบ
    - นับข้อความที่ broker ตอบรับเทียบกับที่ส่ง และรอคิวระบายก่อนตัดการเชื่อมต่อ
    - ใส่ ts เอง (เวลาที่ "วัด") ไม่ปล่อยให้ ThingsBoard ประทับเวลาตอนรับ

ใช้
    python test_scripts/thingsboard/tb_send_fake.py --dry-run          # ดู payload ไม่ต่อเน็ต
    python test_scripts/thingsboard/tb_send_fake.py                    # ส่ง 20 ข้อความ ทุก 3 s
    python test_scripts/thingsboard/tb_send_fake.py --count 40 --anomaly-from 20
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import threading
import time
from pathlib import Path

TOPIC = "v1/devices/me/telemetry"
DEFAULT_HOST = "mqtt.eu.thingsboard.cloud"   # บัญชีของเราอยู่ region EU (Check connectivity 2026-12-16)
SECRETS_FILE = Path("secrets") / "thingsboard.env"

BASE = {"rms_x": 0.020, "rms_y": 0.015, "rms_z": 0.030}   # g · ค่าสมมติ ไม่ใช่ค่าวัด
NOISE = 0.05                                              # 5% ของค่ากลาง
ANOMALY_GAIN = 3.0


def repo_root() -> Path:
    """ไต่ขึ้นหา config.yaml จากตำแหน่งไฟล์นี้ (ไม่ import src.paths ให้สคริปต์ยืนเดี่ยวได้)"""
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


def load_settings(args: argparse.Namespace) -> tuple[str, str | None]:
    file_vals = read_env_file(repo_root() / SECRETS_FILE)
    host = args.host or os.environ.get("TB_HOST") or file_vals.get("TB_HOST") or DEFAULT_HOST
    token = os.environ.get("TB_TOKEN") or file_vals.get("TB_TOKEN")
    if token and "paste" in token.lower():
        token = None          # ยังเป็นค่าตัวอย่างอยู่
    return host, token


def make_values(seq: int, anomaly_from: int | None, rng: random.Random) -> dict:
    vals = {k: v * (1 + rng.gauss(0, NOISE)) for k, v in BASE.items()}
    if anomaly_from is not None and seq >= anomaly_from:
        vals["rms_x"] *= ANOMALY_GAIN
    vals["temp_c"] = 30.0 + rng.gauss(0, 0.2)
    vals = {k: round(v, 5) for k, v in vals.items()}
    vals["seq"] = seq
    return vals


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", help=f"MQTT host (ค่าเริ่มต้น {DEFAULT_HOST})")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--count", type=int, default=20, help="จำนวนข้อความ (ค่าเริ่มต้น 20)")
    ap.add_argument("--period", type=float, default=3.0, help="วินาทีระหว่างข้อความ")
    ap.add_argument("--anomaly-from", type=int, default=None,
                    help="ตั้งแต่ข้อความที่ N ให้ rms_x สูงขึ้น 3 เท่า")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--dry-run", action="store_true", help="พิมพ์ payload อย่างเดียว ไม่ต่อเน็ต")
    args = ap.parse_args()

    if args.count < 1:
        ap.error("--count ต้อง ≥ 1")
    if args.count > 500:
        ap.error("--count เกิน 500 — ระวังโควตา data points ของแผน Free (ตั้งใจจริงให้แก้ค่าในโค้ด)")

    rng = random.Random(args.seed)
    host, token = load_settings(args)
    points = args.count * (len(BASE) + 2)
    print(f"host {host}:{args.port} · {args.count} ข้อความ ทุก {args.period} s · ≈ {points} data points")

    if args.dry_run:
        for seq in range(1, min(args.count, 5) + 1):
            payload = {"ts": int(time.time() * 1000), "values": make_values(seq, args.anomaly_from, rng)}
            print(json.dumps(payload))
        if args.count > 5:
            print(f"... (แสดง 5 จาก {args.count})")
        print(f"token: {'พบ' if token else 'ยังไม่มี'} (dry-run ไม่ได้ใช้)")
        return 0

    if not token:
        print(
            "❌ ไม่พบ access token\n"
            f"   สร้างไฟล์ {SECRETS_FILE.as_posix()} ที่ root ของ repo แล้วใส่บรรทัด\n"
            "       TB_TOKEN=<access token ของ device>\n"
            "   (คัดจาก ThingsBoard → Devices → เลือก device → Copy access token)\n"
            "   หรือตั้งตัวแปร $env:TB_TOKEN ใน PowerShell")
        return 2

    import paho.mqtt.client as mqtt

    connected = threading.Event()
    state = {"rc": None, "acked": 0}

    def on_connect(_c, _u, _flags, reason_code, _props):
        state["rc"] = reason_code
        connected.set()

    def on_publish(*_a, **_k):
        state["acked"] += 1

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id=f"pdm-fake-{rng.randint(1000, 9999)}")
    client.username_pw_set(token)          # ThingsBoard: username = access token · ไม่มีรหัสผ่าน
    client.on_connect = on_connect
    client.on_publish = on_publish

    try:
        client.connect(host, args.port, keepalive=60)
    except OSError as e:
        print(f"❌ ต่อ {host}:{args.port} ไม่ได้: {e}\n   ตรวจเน็ต · host · firewall ของบริษัทอาจบล็อกพอร์ต 1883")
        return 3
    client.loop_start()

    if not connected.wait(15):
        print("❌ ไม่ได้คำตอบ CONNACK ภายใน 15 s")
        client.loop_stop()
        return 3
    rc = state["rc"]
    if rc is not None and getattr(rc, "is_failure", False):
        print(f"❌ broker ปฏิเสธ: {rc}\n   ถ้าเป็น Not authorized / Bad user name → access token ผิด · device ถูกลบ\n   · หรือ **host ผิด region** (บัญชี EU ต้องใช้ mqtt.eu.thingsboard.cloud · token ของ region หนึ่งใช้กับอีก region ไม่ได้)")
        client.loop_stop()
        return 4
    print("✅ ต่อติดแล้ว เริ่มส่ง")

    sent = 0
    try:
        for seq in range(1, args.count + 1):
            vals = make_values(seq, args.anomaly_from, rng)
            payload = {"ts": int(time.time() * 1000), "values": vals}
            info = client.publish(TOPIC, json.dumps(payload), qos=1)
            if info.rc != mqtt.MQTT_ERR_SUCCESS:
                print(f"⚠️ publish seq={seq} ไม่เข้าคิว rc={info.rc}")
            else:
                sent += 1
            flag = "  ← anomaly" if args.anomaly_from and seq >= args.anomaly_from else ""
            print(f"  seq {seq:>3}  rms_x {vals['rms_x']:.4f}  rms_y {vals['rms_y']:.4f}  "
                  f"rms_z {vals['rms_z']:.4f}  temp {vals['temp_c']:.1f}{flag}")
            if seq < args.count:
                time.sleep(args.period)
    except KeyboardInterrupt:
        print("หยุดกลางทาง (Ctrl+C)")

    deadline = time.time() + 15
    while state["acked"] < sent and time.time() < deadline:
        time.sleep(0.05)
    client.loop_stop()
    client.disconnect()

    print(f"\nส่ง {sent} · broker ตอบรับ {state['acked']}")
    if state["acked"] < sent:
        print("❌ ตอบรับไม่ครบ — ข้อความบางส่วนอาจไม่ถึง")
        return 5
    print("✅ ครบ → ไปดูที่ ThingsBoard: device → Latest telemetry ต้องเห็น seq ล่าสุด = "
          f"{args.count if sent == args.count else sent}")
    print("   ⚠️ broker ตอบรับ ≠ ขึ้น dashboard แล้ว — ต้องเปิดดูเองว่ากราฟมีจุดครบ (นับจาก seq)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
