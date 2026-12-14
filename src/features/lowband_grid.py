"""ตาราง feature ของ MAFAULDA เมื่อลด sampling rate ลงเท่า ADXL345

**คำถาม** ถ้าเครื่องจักรเดียวกันถูกวัดด้วย ADXL345 แทนเซ็นเซอร์ 51.2 kHz
ตัวตรวจจับยังจับความเสียหายได้แค่ไหน และเสียอะไรไป

**คุมตัวแปร** ทุกแบบใช้หน้าต่างยาวเท่ากัน 1.28 วินาที ตัดที่ตำแหน่งเดียวกัน
3 หน้าต่างต่อไฟล์ เพราะ ``env_floor`` เคยพุ่ง 272% เพียงเพราะเปลี่ยนความยาวหน้าต่าง
ถ้าหน้าต่างไม่เท่ากัน จะแยกไม่ออกว่าผลต่างมาจาก fs หรือจากหน้าต่าง

| แบบ | fs | n | ตัวชี้วัด |
|---|---:|---:|---|
| ``ref51k`` | 51,200 | 65,536 | 12 ตัวเดิม (มี envelope, e_high) |
| ``lb3200`` | 3,200 | 4,096 | 8 ตัวย่านต่ำ ← ADXL345 ODR 3,200 |
| ``lb3200q`` | 3,200 | 4,096 | เหมือนบน + ปัดเป็นขั้น 3.9 mg ของ ADXL345 |
| ``lb1600`` | 1,600 | 2,048 | 8 ตัวย่านต่ำ ← ADXL345 ODR 1,600 (แผนเริ่มต้นของพัดลม) |

อ่านเฉพาะไฟล์ในขอบเขตยุติธรรมของ ``eval_detector.fair_subset`` (13.1-61.2 Hz ·
bearing 0 g · imbalance ทุกมวล) เพราะไฟล์นอกขอบเขตไม่ถูกใช้อยู่แล้ว

รัน:
    python src/features/lowband_grid.py --limit 6    # ลองจับเวลา (เขียน -partial.csv)
    python src/features/lowband_grid.py              # เต็มชุด
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.data import mafaulda as mf  # noqa: E402
from src.features import lowband  # noqa: E402
from src.features.feature_grid import search_tol_hz  # noqa: E402
from src.features.feature_grid import window_p2p as p2p_full  # noqa: E402
from src.features.p2p_grid import WINDOW_MS  # noqa: E402
from src.features.screen_signatures import channel_features  # noqa: E402
from src.models.eval_detector import HZ_HI, HZ_LO  # noqa: E402
from src.paths import processed_dir, repo_root, sampling_rate  # noqa: E402

CHANNELS = ["u_axial", "u_radial", "u_tang", "o_axial", "o_radial", "o_tang"]
WIN_S = 1.28
N_WIN = 3
FS_IN = sampling_rate()

# แบบ: (fs, quantize)
VARIANTS = {
    "ref51k": (FS_IN, False),
    "lb3200": (3200.0, False),
    "lb3200q": (3200.0, True),
    "lb1600": (1600.0, False),
}


def out_path(tag: str, partial: bool) -> Path:
    name = f"feature_grid_lb-{tag}.csv"
    if partial:
        name = name.replace(".csv", "-partial.csv")
    return processed_dir() / name


def one_file(args: tuple) -> dict[str, list[dict]]:
    path, meta, rot = args
    d = mf.load(path, CHANNELS)
    out: dict[str, list[dict]] = {t: [] for t in VARIANTS}
    for tag, (fs, q) in VARIANTS.items():
        n = int(round(WIN_S * fs))
        n = 65_536 if tag == "ref51k" else n
        sigs = {}
        for ch in CHANNELS:
            x = d[ch].to_numpy(dtype=float)
            if fs != FS_IN:
                x = lowband.decimate(x, FS_IN, fs)
            if q:
                x = lowband.quantize(x)
            sigs[ch] = x
        tol = search_tol_hz(n, rot, fs)
        for w in range(N_WIN):
            row = dict(meta) | {"win": w, "win_fs": fs, "win_n": n}
            for ch, x in sigs.items():
                seg = x[w * n:(w + 1) * n]
                if len(seg) < n:
                    raise RuntimeError(f"{path}: หน้าต่าง {w} สั้นกว่า {n}")
                if tag == "ref51k":
                    row[f"{ch}.p2p"] = p2p_full(seg, int(WINDOW_MS / 1000 * fs))
                    feats = channel_features(seg, rot, tol_hz=tol, fs=fs)
                else:
                    feats = lowband.lowband_features(seg, rot, fs, tol_hz=tol)
                for k, v in feats.items():
                    row[f"{ch}.{k}"] = v
            out[tag].append(row)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limit", type=int, default=None,
                    help="จำกัดจำนวนไฟล์ไว้จับเวลา (เขียน ...-partial.csv ไม่ทับของจริง)")
    ap.add_argument("--workers", type=int, default=max((os.cpu_count() or 2) - 1, 1))
    args = ap.parse_args()

    idx = mf.build_index()
    bearing = idx.cls.isin(["underhang", "overhang"])
    idx = idx[(~bearing | (idx.mass_g == 0)) & idx.rot_hz.between(HZ_LO, HZ_HI)]
    if args.limit:
        # เอาทุกคลาสมาบ้าง ไม่ใช่แค่หัวตาราง
        idx = idx.groupby("cls", group_keys=False).head(max(args.limit // 6, 1))
    speeds = mf.speed_hz(idx)
    jobs = []
    for i, r in idx.iterrows():
        meta = {"rel": r["rel"], "cls": r["cls"], "subclass": r["subclass"],
                "mass_g": r["mass_g"], "severity": r["severity"],
                "rot_hz": r["rot_hz"], "rot_hz_used": float(speeds.loc[i])}
        jobs.append((r["path"], meta, float(speeds.loc[i])))
    print(f"{len(jobs)} ไฟล์ · {len(VARIANTS)} แบบ · {N_WIN} หน้าต่าง x {WIN_S} s "
          f"· {args.workers} โปรเซส", flush=True)

    rows: dict[str, list[dict]] = {t: [] for t in VARIANTS}
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        for i, res in enumerate(ex.map(one_file, jobs, chunksize=4), start=1):
            for t, rr in res.items():
                rows[t].extend(rr)
            if i % 100 == 0 or i == len(jobs):
                el = time.time() - t0
                print(f"  {i}/{len(jobs)}  {el / 60:.1f} นาที  "
                      f"เหลือราว {el / i * (len(jobs) - i) / 60:.1f} นาที", flush=True)

    for t, rr in rows.items():
        tab = pd.DataFrame(rr)
        p = out_path(t, partial=args.limit is not None)
        tab.to_csv(p, index=False)
        nan = tab[[c for c in tab.columns if "." in c]].isna().sum().sum()
        print(f"{t:8s} -> {p.relative_to(repo_root())}  {len(tab):,} แถว  "
              f"ค่าว่าง {nan}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
