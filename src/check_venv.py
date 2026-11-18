#!/usr/bin/env python
"""ตรวจว่า venv ลงครบจริง ไม่ใช่แค่ `pip list` บอกว่าครบ

🚨 **ปัญหาที่สคริปต์นี้มีไว้จับ** (เจอจริง 2026-11-18 ตอนย้ายโฟลเดอร์โปรเจกต์)

`pip install -r requirements.txt` ถูกขัดจังหวะกลางทาง ผลคือ PyYAML เหลือแต่
``pyyaml-6.0.3.dist-info`` โดย**ไม่มีโฟลเดอร์ ``yaml/``**

    >>> pip list | grep PyYAML
    PyYAML   6.0.3          <- pip บอกว่าลงแล้ว
    >>> python -c "import yaml"
    ModuleNotFoundError: No module named 'yaml'

และ **สั่ง ``pip install -r requirements.txt`` ซ้ำก็ไม่ช่วย** เพราะ pip อ่าน
``dist-info`` แล้วถือว่าเงื่อนไขครบ จึงข้ามไปโดยไม่เตือนอะไร

> **pip เชื่อ metadata ไม่ได้เดินไปดูว่าไฟล์อยู่จริงไหม**
> venv ที่ลงไม่จบจึง "ดูเหมือนครบ" ตลอดไปจนกว่าจะมีใคร import ตัวนั้นจริง

สคริปต์นี้จึง**ตรวจสองชั้นที่ pip ไม่ตรวจ**

1. ``importlib.util.find_spec()`` ของทุกโมดูลระดับบนสุดที่แพ็กเกจประกาศไว้
   — เดินเส้นทางเดียวกับที่โค้ดเราใช้จริง ไม่ใช่เส้นทางที่ pip ใช้
2. ไฟล์ที่ ``RECORD`` ของแพ็กเกจระบุไว้ มีอยู่บนดิสก์จริงหรือไม่
   — จับกรณีที่ไฟล์หายไปบางส่วนแต่โมดูลยัง import ผ่าน

**ไม่มีตารางแปลงชื่อเขียนไว้ในโค้ด** (PyYAML->yaml, scikit-learn->sklearn,
paho-mqtt->paho) เพราะอ่านจาก metadata ของแพ็กเกจเอง จึงใช้กับของที่เพิ่ม
เข้า ``requirements.txt`` ในอนาคตได้โดยไม่ต้องมาแก้สคริปต์

ใช้เมื่อไร
    * หลังสร้าง venv ใหม่ทุกครั้ง
    * หลังย้ายโฟลเดอร์โปรเจกต์
    * ตอนตั้งเครื่องใหม่ (Raspberry Pi หรือเครื่องของคนอื่นที่ clone ไป)

    python src/check_venv.py           # เงียบ = ผ่าน, exit 0
    python src/check_venv.py --fix     # พิมพ์คำสั่งแก้ให้ ไม่ได้รันเอง
"""
from __future__ import annotations

import argparse
import importlib.metadata as md
import importlib.util
import re
import sys
from pathlib import Path

CONFIG_FILENAME = "config.yaml"


def repo_root() -> Path:
    """ไต่ขึ้นจากไฟล์นี้จนเจอโฟลเดอร์ที่มี config.yaml

    🚩 **เขียนซ้ำที่นี่โดยเจตนา ห้ามเปลี่ยนไปเรียก `src.paths.repo_root()`**

    `src/paths.py` มี `import yaml` อยู่ที่หัวไฟล์ ดังนั้นถ้าดึงมาใช้
    **สคริปต์นี้จะตายไปพร้อมกับสิ่งที่มันมีหน้าที่รายงาน** ซึ่งเกิดขึ้นจริง
    ตอนทดสอบด้วยการแกล้งลบโฟลเดอร์ `yaml/` ทิ้ง ได้ `ModuleNotFoundError`
    แทนที่จะได้รายงานว่า PyYAML พัง

    > **ตัวตรวจ venv ต้องไม่พึ่ง venv ที่ยังไม่รู้ว่าดีหรือเสีย**
    > ใช้ได้แต่ stdlib เท่านั้น ไม่ว่าจะสะดวกแค่ไหนก็ห้ามเรียกโมดูลในโปรเจกต์
    """
    for cand in [Path(__file__).resolve().parent, *Path(__file__).resolve().parents]:
        if (cand / CONFIG_FILENAME).is_file():
            return cand
    raise FileNotFoundError(
        f"หา {CONFIG_FILENAME} ไม่เจอ เมื่อไต่ขึ้นจาก {Path(__file__).resolve()}")


# ตัดตัวระบุเวอร์ชันและ extras ออกจากบรรทัดใน requirements.txt
_REQ = re.compile(r"^\s*([A-Za-z0-9._-]+)")


def wanted() -> list[str]:
    """ชื่อแพ็กเกจที่ requirements.txt ขอ โดยข้ามคอมเมนต์และบรรทัดว่าง

    บรรทัดที่ถูกคอมเมนต์ไว้ (เช่น ``# onnxruntime>=1.18`` ของ Checkpoint 4)
    ยังไม่ต้องมี จึงไม่นับ
    """
    path = repo_root() / "requirements.txt"
    names = []
    for line in path.read_text(encoding="ascii").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = _REQ.match(line)
        if m:
            names.append(m.group(1))
    return names


def top_levels(dist: md.Distribution) -> list[str]:
    """โมดูลระดับบนสุดที่แพ็กเกจนี้ติดตั้งไว้ อ่านจาก metadata ของมันเอง

    ``top_level.txt`` เป็นแหล่งที่ตรงที่สุด แต่ wheel ยุคใหม่บางตัวไม่มี
    จึงถอยไปอนุมานจาก ``RECORD`` แล้วถอยไปใช้ชื่อแพ็กเกจเป็นทางสุดท้าย
    """
    try:
        txt = dist.read_text("top_level.txt")
    except Exception:
        txt = None
    if txt:
        mods = [ln.strip() for ln in txt.splitlines() if ln.strip()]
        if mods:
            return mods

    mods = set()
    for f in dist.files or []:
        parts = Path(str(f)).parts
        if not parts or parts[0].endswith((".dist-info", ".data")):
            continue
        head = parts[0]
        if len(parts) > 1:
            cand = head                          # เป็นโฟลเดอร์แพ็กเกจ
        elif head.endswith(".py"):
            cand = head[:-3]                     # เป็นโมดูลไฟล์เดียว
        else:
            continue
        # 🚩 ต้องกรองด้วย isidentifier() ไม่งั้นเตือนผิด
        # numpy/pandas/scipy แถมโฟลเดอร์ DLL ชื่อ `numpy.libs` `pandas.libs`
        # `scipy.libs` มาวางที่ชั้นบนสุดของ site-packages ด้วย ซึ่งมีจุดในชื่อ
        # จึงเป็นชื่อโมดูลที่ import ได้ไม่ได้เลย ถ้าไม่กรองจะรายงานว่า
        # แพ็กเกจหลักสามตัวพังทั้งที่ปกติดี (เจอตอนทดสอบรอบแรก)
        if cand.isidentifier():
            mods.add(cand)
    if mods:
        return sorted(mods)

    return [dist.metadata["Name"].replace("-", "_").lower()]


def missing_files(dist: md.Distribution) -> int:
    """จำนวนไฟล์ที่ metadata ระบุไว้แต่ไม่มีอยู่จริง (ไม่นับ .pyc)"""
    n = 0
    for f in dist.files or []:
        s = str(f)
        if s.endswith(".pyc") or "__pycache__" in s:
            continue
        try:
            if not (dist.locate_file(f)).exists():
                n += 1
        except Exception:
            n += 1
    return n


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--fix", action="store_true",
                    help="พิมพ์คำสั่งที่ใช้แก้ออกมา (ไม่ได้รันให้)")
    args = ap.parse_args()

    print(f"interpreter   {sys.executable}")
    print(f"repo_root     {repo_root()}")
    print()

    broken: list[str] = []
    absent: list[str] = []
    partial: list[tuple[str, int]] = []

    for pkg in wanted():
        try:
            dist = md.distribution(pkg)
        except md.PackageNotFoundError:
            print(f"  [ ไม่ได้ลง ] {pkg}")
            absent.append(pkg)
            continue

        ver = dist.metadata["Version"]
        mods = top_levels(dist)
        dead = [m for m in mods if importlib.util.find_spec(m) is None]

        if dead:
            # ตรงนี้คือกรณีของ PyYAML ที่เจอจริง: dist-info อยู่ ไฟล์ไม่อยู่
            print(f"  [   พัง   ] {pkg} {ver} — import ไม่ได้: {', '.join(dead)}")
            broken.append(pkg)
            continue

        n = missing_files(dist)
        if n:
            print(f"  [ ไม่ครบ  ] {pkg} {ver} — ไฟล์หาย {n} รายการ")
            partial.append((pkg, n))
        else:
            print(f"  [   ผ่าน   ] {pkg} {ver}")

    bad = absent + broken + [p for p, _ in partial]
    print()
    if not bad:
        print(f"✅ ครบทั้ง {len(wanted())} แพ็กเกจ import ได้จริงทุกตัว")
        return 0

    print(f"🔴 มีปัญหา {len(bad)} แพ็กเกจ: {', '.join(bad)}")
    print()
    print("⚠️ pip list จะยังรายงานว่าตัวที่ 'พัง' ติดตั้งแล้ว และ")
    print("   pip install -r requirements.txt จะข้ามมันไป เพราะอ่าน dist-info")
    print("   ต้องใช้ --force-reinstall เท่านั้น")
    if args.fix:
        print()
        exe = Path(sys.executable)
        print(f'  "{exe}" -m pip install --force-reinstall --no-cache-dir '
              + " ".join(bad))
    else:
        print("\n   ดูคำสั่งแก้ด้วย: python src/check_venv.py --fix")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
