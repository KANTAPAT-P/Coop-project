"""ตัวชี้วัดย่านความถี่ต่ำ สำหรับ accelerometer ดิจิทัลอย่าง ADXL345 (fs 1,600-3,200 Hz)

**ทำไมต้องมีโมดูลแยก** `channel_features()` ใน `screen_signatures.py` ปฏิเสธ
fs ที่ Nyquist ต่ำกว่า 10 kHz โดยเจตนา เพราะ `e_high` (2-10 kHz) และตระกูล
envelope (2-5 kHz) คำนวณไม่ได้ ถ้าปล่อยผ่าน ย่านที่นับจะแคบลงเงียบๆ
**ที่นี่จึงนิยามชุดใหม่ที่มีเฉพาะตัวที่ใช้ได้จริง ไม่แอบตัดของเดิม**

| ตัวชี้วัด | นิยาม | ต่างจากของเดิมตรงไหน |
|---|---|---|
| `p2p` | มัธยฐาน max-min ของหน้าต่างย่อย 67 ms | เหมือนเดิม |
| `rms` | หลัง high-pass 10 Hz | ย่านแคบลงเหลือถึง Nyquist ของ fs ใหม่ |
| `kurt` | Pearson (ไม่ใช่ excess, ไซน์ = 1.5) | เหมือนเดิม |
| `crest` | max(abs(x)) / rms | เหมือนเดิม |
| `h1_frac` | พลังงานที่ 1x / พลังงานรวม | เหมือนเดิม |
| `r21` | พีค 2x / พีค 1x | เหมือนเดิม |
| `e_low` | สัดส่วนพลังงาน 5 Hz ถึง 10x ความเร็วรอบ | ตัวหารเปลี่ยนเป็น 5 Hz ถึง `top` |
| `e_mid` | สัดส่วนพลังงาน 10x ถึง `top` | เดิมไปถึง 2 kHz |

``top = 0.8 x Nyquist`` เพราะเหนือจากนั้นคือย่านเปลี่ยนผ่านของฟิลเตอร์กันรอยพับ
(anti-alias) ทั้งของ ``resample_poly`` ที่ใช้จำลอง และของ ADXL345 เอง
ถ้านับถึง Nyquist พอดี ส่วนปลายจะเป็นพลังงานที่ฟิลเตอร์กินไปครึ่งๆ กลางๆ

🚨 **นิยามในไฟล์นี้คือต้นฉบับที่เฟิร์มแวร์ C บน MCU ต้องให้ผลตรงกัน**
ทุกข้อข้างล่างคือจุดที่ C กับ Python ต่างกันได้โดยไม่มี error ใดๆ

1. **kurtosis แบบ Pearson** (``fisher=False``) ไม่ใช่ excess ต่างกันอยู่ 3 พอดี
2. **ลบค่าเฉลี่ยก่อนคำนวณโมเมนต์** และคำนวณสองรอบ ใน float32 ถ้าไม่ลบ
   แรงโน้มถ่วง 1 g จะกินความละเอียดของโมเมนต์ที่ 4 จนหมด
3. **หารด้วย N ไม่ใช่ N-1** ทั้ง rms และ kurtosis (ตาม numpy / scipy ค่าเริ่มต้น)
4. **high-pass 10 Hz แบบ zero-phase** (``sosfiltfilt``) บน MCU ทำไม่ได้แบบเดียวกัน
   เพราะต้องย้อนเวลา ⬜ ต้องตัดสินใจว่าจะใช้ IIR ทางเดียว หรือแค่ลบค่าเฉลี่ย
   แล้ววัดว่าตัวชี้วัดต่างกันเท่าไร
5. **หน้าต่าง Hann + ชดเชย gain** ใน ``spectral.spectrum``
"""

from __future__ import annotations

import numpy as np
from scipy import stats
from scipy.signal import resample_poly, sosfiltfilt

from src.features import spectral
from src.features.screen_signatures import highpass_sos

FEATURES = ["p2p", "rms", "kurt", "crest", "h1_frac", "r21", "e_low", "e_mid"]
P2P_SUB_MS = 66.67          # หน้าต่างย่อยของ p2p เท่ากับ p2p_grid.WINDOW_MS
TOP_FRAC = 0.8              # นับพลังงานถึง 0.8 x Nyquist

# ADXL345 โหมด full resolution: 3.9 mg/LSB (ค่า typical จาก datasheet)
ADXL345_LSB_G = 0.0039


def decimate(x: np.ndarray, fs_in: float, fs_out: float) -> np.ndarray:
    """ลด sampling rate ด้วยตัวกรองกันรอยพับ (FIR ของ ``resample_poly``)

    ต้องหารลงตัว 51,200 / 3,200 = 16 และ / 1,600 = 32 พอดี จึงไม่ต้อง
    ประมาณอัตราส่วนแบบ 20 kHz (25/64)

    ⚠️ **นี่คือกรณีที่ดีกว่าของจริง** ฟิลเตอร์ของ ``resample_poly`` ชันและกันรอยพับ
    ได้ดีมาก ส่วน ADXL345 ระบุแค่ว่าแบนด์วิดท์ = ODR/2 พลังงานเหนือ Nyquist
    อาจพับลงมาปนในย่านที่วัด **ผลการทดลองนี้จึงเป็นขอบบนของสิ่งที่ ADXL345 ทำได้**
    """
    ratio = fs_in / fs_out
    down = int(round(ratio))
    if abs(ratio - down) > 1e-9:
        raise ValueError(f"fs_in / fs_out = {ratio} ไม่ใช่จำนวนเต็ม")
    return resample_poly(np.asarray(x, dtype=float), up=1, down=down)


def quantize(x: np.ndarray, lsb_g: float = ADXL345_LSB_G) -> np.ndarray:
    """ปัดเป็นขั้นของ ADC แบบ ADXL345 (หน่วย g)

    จำลองแค่ความละเอียด ไม่ได้จำลองสัญญาณรบกวนของเซ็นเซอร์
    ⬜ noise floor จริงของ ADXL345 ต้องวัดจากของจริงตอนพัดลมหยุด
    """
    return np.round(np.asarray(x, dtype=float) / lsb_g) * lsb_g


def window_p2p(x: np.ndarray, fs: float) -> float:
    win = max(int(P2P_SUB_MS / 1000.0 * fs), 2)
    n = len(x) // win
    seg = x[:n * win].reshape(n, win)
    return float(np.median(seg.max(axis=1) - seg.min(axis=1)))


def lowband_features(x: np.ndarray, rot: float, fs: float,
                     tol_hz: float) -> dict[str, float]:
    """ตัวชี้วัด 8 ตัวของหนึ่งช่อง ที่ fs ใดก็ได้ที่ Nyquist >= 10x ความเร็วรอบ

    ``tol_hz`` **บังคับส่ง** (ไม่มีค่าเริ่มต้น) เพราะค่าเริ่มต้น 2% ของความเร็วรอบ
    แคบกว่าหนึ่งช่องความถี่ของหน้าต่างสั้น แล้ว ``h1_frac`` ได้ 0 เงียบๆ
    — กับดักที่เคยเจอจริงใน CLAUDE.md หัวข้อ 7
    """
    top = TOP_FRAC * fs / 2.0
    if 10.0 * rot >= top:
        raise ValueError(
            f"10x ความเร็วรอบ = {10 * rot:.0f} Hz เกินย่านที่นับได้ {top:.0f} Hz "
            f"ที่ fs = {fs:,.0f} Hz — e_mid จะว่าง")
    p2p = window_p2p(x - x.mean(), fs)
    x = sosfiltfilt(highpass_sos(fs), x - x.mean())
    rms = float(np.sqrt(np.mean(x ** 2)))
    f, m = spectral.spectrum(x, fs)
    power = m ** 2
    total = float(power[(f > 5) & (f < top)].sum())

    a1 = spectral.peak_near(f, m, rot, tol_frac=tol_hz / rot)[1]
    a2 = spectral.peak_near(f, m, 2 * rot, tol_frac=tol_hz / (2 * rot))[1]

    def frac(lo, hi):
        return float(power[(f >= lo) & (f < hi)].sum()) / total

    return {
        "p2p": p2p,
        "rms": rms,
        "kurt": float(stats.kurtosis(x, fisher=False)),
        "crest": float(np.max(np.abs(x)) / rms),
        "h1_frac": float((a1 / np.sqrt(2)) ** 2 / rms ** 2),
        "r21": float(a2 / a1) if a1 > 0 else np.nan,
        "e_low": frac(5, 10 * rot),
        "e_mid": frac(10 * rot, top),
    }
