"""เทียบตัวตรวจจับเมื่อลด sampling rate และจำนวนช่องลงเท่า ADXL345 ตัวเดียว

ใช้ ``eval_detector.py`` **ตัวเดิมทุกบรรทัด** เป็นเครื่องวัด เปลี่ยนแค่ตารางที่ป้อน
เพราะ "การวัดด้วยเครื่องมือตัวเดียวกับที่ใช้พบปัญหา คือการทดสอบที่ตรงที่สุด"
(CLAUDE.md หัวข้อ 7) ถ้าเขียนการประเมินใหม่ จะแยกไม่ออกว่าผลต่างมาจาก fs
หรือจากวิธีวัดที่เปลี่ยน

ตารางสร้างก่อนด้วย ``python src/features/lowband_grid.py``

🚨 ``eval_detector.py`` เขียนรายงานลง ``experiments/<วันนี้>-anomaly-detector.md``
และโมเดลลง ``models/baseline-normal.json`` เป็นค่าเริ่มต้น สคริปต์นี้
**ส่ง ``--out`` ไปที่อื่นเสมอ** และ**ไม่ยอมรันถ้ามีรายงานของวันนี้อยู่แล้ว**
เพราะจะเขียนทับของจริงโดยไม่มีอะไรเตือน

รัน:
    python src/models/eval_lowband.py
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.paths import interim_dir, processed_dir, repo_root  # noqa: E402

OVER = ["o_axial", "o_radial", "o_tang"]
UNDER = ["u_axial", "u_radial", "u_tang"]

# (ชื่อ, ตารางต้นทาง, ช่องที่เก็บไว้ หรือ None = ทั้ง 6)
RUNS = [
    ("51200-6ch", "ref51k", None),
    ("3200-6ch", "lb3200", None),
    ("3200q-6ch", "lb3200q", None),
    ("1600-6ch", "lb1600", None),
    ("51200-over3", "ref51k", OVER),
    ("3200-over3", "lb3200", OVER),
    ("1600-over3", "lb1600", OVER),
    ("51200-under3", "ref51k", UNDER),
    ("3200-under3", "lb3200", UNDER),
    ("1600-under3", "lb1600", UNDER),
]
N_SUBGROUPS = 23    # แถวในตาราง recall แยกตามชนิดของ eval_detector
K, M = 3, 3     # ตารางมี 3 หน้าต่างต่อไฟล์ ด่าน 5 ใน 6 จึงครบไม่ได้


def grab(pattern: str, text: str, what: str) -> re.Match:
    """regex ที่ไม่เจอต้องส่งเสียง — ตัวตรวจที่ไม่เคยจับอะไรได้อันตรายกว่าไม่มี"""
    m = re.search(pattern, text, flags=re.M)
    if m is None:
        raise SystemExit(f"หา '{what}' ในรายงานไม่เจอ — รูปแบบของ eval_detector เปลี่ยน?")
    return m


def parse(md: str) -> tuple[dict, pd.DataFrame]:
    s = {}
    s["recall_msg"] = float(grab(r"^\| recall ต่อข้อความ .*\| \*\*([\d.]+)\*\* \|$",
                                 md, "recall ต่อข้อความ").group(1))
    s["recall_gate"] = float(grab(r"^\| \*\*recall ต่อเครื่อง.*\| \*\*([\d.]+)\*\* \|$",
                                  md, "recall ต่อเครื่อง").group(1))
    m = grab(r"^\| \*\*เตือนผิด ต่อไฟล์\*\*.*\| (\d+)/(\d+) = [\d.]+ \|$", md, "เตือนผิดต่อไฟล์")
    s["fp_files"] = f"{m.group(1)}/{m.group(2)}"
    s["vote_min"] = int(grab(r"อย่างน้อย \*\*(\d+) ตัว\*\*", md, "vote_min").group(1))
    s["n_feat"] = int(grab(r"ไฟล์ (\d+) ตัวชี้วัด", md, "จำนวนตัวชี้วัด").group(1))
    # 🚨 แถวที่ recall ต่ำมี " ⚠️" ต่อท้าย รอบแรกลืมข้อนี้แล้ว regex ทิ้ง
    # **แถวที่แย่ที่สุด**ไปเงียบๆ จึงนับแถวแล้วล้มถ้าไม่ครบ
    rows = re.findall(r"^\| ([\w-]+) \| ([\w.]+) \| (\d+) \| (\d+) \| \*\*([\d.]+)\*\*(?: ⚠️)? \|$",
                      md, flags=re.M)
    if len(rows) != N_SUBGROUPS:
        raise SystemExit(f"ตาราง recall แยกตามชนิดได้ {len(rows)} แถว ไม่ใช่ {N_SUBGROUPS}")
    per = pd.DataFrame(rows, columns=["cls", "sub", "n", "hit", "recall"])
    per["recall"] = per.recall.astype(float)
    return s, per


def auc_check(grid: pd.DataFrame) -> dict:
    """AUC ที่ไม่ขึ้นกับเกณฑ์ ไว้ตรวจไขว้ recall

    recall ของ eval_detector วัดที่ ``vote_min`` ซึ่งตั้งจาก**ไฟล์ปกติที่แย่ที่สุด
    ไฟล์เดียว**ใน 28 ไฟล์ที่ใช้เทรน ค่าจึงกระโดดได้ระหว่างแบบด้วยเหตุบังเอิญ
    ของไฟล์เดียว AUC ใช้ทุกไฟล์ จึงนิ่งกว่า

    ใช้การแบ่งเดียวกับ eval_detector ทุกประการ (เทรนบนไฟล์ปกติ 60% ·
    วัดกับไฟล์ปกติที่กันไว้ 40% เทียบกับไฟล์ที่เสียทั้งหมด)
    **หน่วยคือไฟล์** (ค่าเฉลี่ยของ 3 หน้าต่าง) ไม่ใช่หน้าต่าง
    """
    import numpy as np
    from sklearn.metrics import roc_auc_score
    from src.models import detector
    from src.models.eval_detector import FAULT_CLASSES, fair_subset, split_normal

    sub = fair_subset(grid)
    feats = [c for c in grid.columns if "." in c]
    train, hold = split_normal(sub[sub.cls == "normal"])
    fault = sub[sub.cls.isin(FAULT_CLASSES)]
    m = detector.fit(train[feats].to_numpy(), train.rot_hz.to_numpy(), feats)

    def per_file(df):
        z = np.abs(m.score_array(df[feats].to_numpy(), df.rot_hz.to_numpy()))
        d = pd.DataFrame({"rel": df.rel.to_numpy(),
                          "votes": np.nansum(z > 3.0, axis=1) / len(feats),
                          "meanz": np.nanmean(z, axis=1)})
        return d.groupby("rel")[["votes", "meanz"]].mean()

    h, f = per_file(hold), per_file(fault)
    y = np.r_[np.zeros(len(h)), np.ones(len(f))]
    return {"auc_votes": float(roc_auc_score(y, np.r_[h.votes, f.votes])),
            "auc_meanz": float(roc_auc_score(y, np.r_[h.meanz, f.meanz])),
            "n_hold": len(h)}


def main() -> int:
    today = repo_root() / "experiments" / f"{date.today().isoformat()}-anomaly-detector.md"
    if today.exists():
        raise SystemExit(f"มี {today.name} อยู่แล้ว — eval_detector จะเขียนทับ ย้ายออกก่อน")
    work = interim_dir() / "lowband"
    work.mkdir(parents=True, exist_ok=True)

    summary, per_all = [], []
    for name, src, keep in RUNS:
        grid = pd.read_csv(processed_dir() / f"feature_grid_lb-{src}.csv")
        if keep is not None:
            meta = [c for c in grid.columns if "." not in c]
            feats = [c for c in grid.columns if c.split(".")[0] in keep]
            grid = grid[meta + feats]
        tag = name
        gpath = work / f"grid_{tag}.csv"
        grid.to_csv(gpath, index=False)
        r = subprocess.run(
            [sys.executable, str(repo_root() / "src/models/eval_detector.py"),
             "--grid", str(gpath), "--out", str(work / f"model_{tag}.json"),
             "--k", str(K), "--m", str(M)],
            capture_output=True, text=True, encoding="utf-8",
            env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
        if r.returncode != 0:
            print(r.stdout[-2000:], r.stderr[-2000:])
            raise SystemExit(f"eval_detector ล้มที่ {name}")
        md_path = work / f"report_{tag}.md"
        shutil.move(str(today), md_path)
        s, per = parse(md_path.read_text(encoding="utf-8"))
        s = {"แบบ": name} | s | auc_check(grid)
        summary.append(s)
        per_all.append(per.assign(run=name))
        print(f"{name:14s} recall {s['recall_msg']:.3f}  gate {s['recall_gate']:.3f}  "
              f"FP {s['fp_files']}  vote_min {s['vote_min']:2d}  ตัวชี้วัด {s['n_feat']}  "
              f"AUC votes {s['auc_votes']:.3f}  AUC mean|z| {s['auc_meanz']:.3f}",
              flush=True)

    sm = pd.DataFrame(summary)
    per = pd.concat(per_all)
    wide = per.pivot_table(index=["cls", "sub"], columns="run", values="recall",
                           sort=False)[[n for n, _, _ in RUNS]]
    sm.to_csv(work / "summary.csv", index=False)
    wide.to_csv(work / "per_class.csv")
    print(f"\nเขียน {work.relative_to(repo_root())}/summary.csv และ per_class.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
