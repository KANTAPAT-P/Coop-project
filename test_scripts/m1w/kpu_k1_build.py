"""K1: สร้าง autoencoder ตัวจิ๋ว (น้ำหนักสุ่ม) เป็น ONNX → แปลงด้วย ncc v0.2.0-beta4 → kmodel
แล้วเตรียมสคริปต์ให้ M1W รันเทียบกับคำตอบของ onnxruntime บนโน้ตบุ๊ก

ไม่ได้เทรน: คำถามของ K1 คือ "เส้นทาง ONNX → kmodel → KPU ใช้ได้ไหม ผลตรงกันแค่ไหน" เท่านั้น

ใช้ (venv แยกบน D: ที่มี numpy · onnx · onnxruntime — ไม่ใช่ venv ของโปรเจกต์):
  D:/ACER/COOP/kpu-tools/venv/Scripts/python.exe kpu_k1_build.py \
      --ncc D:/ACER/COOP/kpu-tools/ncc-v0.2.0-beta4/ncc.exe --out D:/ACER/COOP/kpu-tools/k1

ภาพเข้า: ขาวดำ 1 ช่อง สูง H=8 กว้าง W=32 (แนวกว้าง = ย่านความถี่ · แนวสูง = หน้าต่างติดกัน)
  ทำไม 8 ไม่ใช่ 4: FAQ ของ nncase บอกว่า KPU เร่งได้เฉพาะ feature map ที่ออกมา >= 4x4
  conv stride 2 บนภาพสูง 4 ได้สูง 2 → หลุดจาก KPU · ภาพสูง 8 ลดครึ่งแล้วยังสูง 4 พอดี
โครง (NCHW):
  1x1x8x32 -Conv3x3 s1-> 8x8x32 -Relu-Conv3x3 s2-> 4x4x16 -Relu-Conv1x1-> 2x4x16 (คอขวด 128 ค่า < 256)
  -Relu-Resize x2 (nearest)-> 2x8x32 -Conv3x3-> 8x8x32 -Relu-Conv3x3-> 1x8x32
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
from onnx import TensorProto, helper, numpy_helper

H, W = 8, 32
RNG = np.random.default_rng(210)


def conv_w(cout, cin, k):
    w = RNG.normal(0, np.sqrt(2.0 / (cin * k * k)), (cout, cin, k, k)).astype(np.float32)
    b = RNG.uniform(0.0, 0.1, cout).astype(np.float32)   # bias บวกเล็กน้อย กัน Relu ดับทั้งชั้น
    return w, b


def build(opset, up):
    nodes, inits = [], []

    def conv(name, x, cout, cin, k, stride, relu):
        w, b = conv_w(cout, cin, k)
        inits.extend([numpy_helper.from_array(w, name + "_w"), numpy_helper.from_array(b, name + "_b")])
        p = k // 2
        nodes.append(helper.make_node("Conv", [x, name + "_w", name + "_b"], [name],
                                      kernel_shape=[k, k], strides=[stride, stride], pads=[p, p, p, p]))
        if not relu:
            return name
        nodes.append(helper.make_node("Relu", [name], [name + "_r"]))
        return name + "_r"

    x = conv("e1", "input", 8, 1, 3, 1, True)
    x = conv("e2", x, 4, 8, 3, 1 if up == "none" else 2, True)
    x = conv("z", x, 2, 4, 1, 1, True)
    if up == "none":                       # ตัดการลด/ขยายทิ้ง ไว้แยกว่าปัญหาอยู่ที่ชั้นไหน
        nodes.append(helper.make_node("Relu", [x], ["up"]))
    elif up == "convt":                    # ConvTranspose k2 s2: 4x16 -> 8x32 พอดี (KPU เร่งบางส่วน)
        wt = RNG.normal(0, 0.7, (2, 2, 2, 2)).astype(np.float32)   # (cin, cout, kh, kw)
        inits.append(numpy_helper.from_array(wt, "up_w"))
        nodes.append(helper.make_node("ConvTranspose", [x, "up_w"], ["up"], kernel_shape=[2, 2], strides=[2, 2]))
    else:
        # 🚨 ตัวนำเข้า Resize ของ ncc beta4 (src/importer/onnx/ops/resize.cpp) อ่าน scales จากโหนด Constant
        #    เท่านั้น ไม่อ่าน initializer (ได้ขนาดขยะ 1x1x3x0) และต้องมี coordinate_transformation_mode เสมอ
        #    (ไม่มี = "Bad optional access") · เอกสารไม่ได้บอกทั้งสองข้อ
        def const(name, arr):
            nodes.append(helper.make_node("Constant", [], [name], value=numpy_helper.from_array(arr, name + "_v")))
        const("up_scales", np.array([1, 1, 2, 2], np.float32))
        if opset >= 11:
            const("up_roi", np.array([], np.float32))
            ins = [x, "up_roi", "up_scales"]
        else:
            ins = [x, "up_scales"]
        nodes.append(helper.make_node("Resize", ins, ["up"], mode="nearest",
                                      coordinate_transformation_mode="asymmetric",
                                      **({"nearest_mode": "floor"} if opset >= 11 else {})))
    x = conv("d1", "up", 8, 2, 3, 1, True)
    conv("output", x, 1, 8, 3, 1, False)        # ncc beta4 ไม่รู้จัก Identity → ให้ conv สุดท้ายชื่อ output เลย
    g = helper.make_graph(nodes, "k1_ae",
                          [helper.make_tensor_value_info("input", TensorProto.FLOAT, [1, 1, H, W])],
                          [helper.make_tensor_value_info("output", TensorProto.FLOAT, [1, 1, H, W])], inits)
    m = helper.make_model(g, opset_imports=[helper.make_opsetid("", opset)], producer_name="k1")
    m.ir_version = 6
    onnx.checker.check_model(m)
    return m


def fake_spectrum_image():
    """ภาพที่หน้าตาคล้ายสเปกโตรแกรม: พื้นลาดลงตามความถี่ + พีคไม่กี่ย่าน + noise · ค่า 0..1"""
    base = np.linspace(0.6, 0.15, W)
    peaks = np.zeros(W)
    for b in RNG.choice(W, 3, replace=False):
        peaks[b] = RNG.uniform(0.2, 0.4)
    img = base[None, :] + peaks[None, :] + RNG.normal(0, 0.03, (H, W))
    return np.clip(img, 0, 1).astype(np.float32)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ncc", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--opset", type=int, default=11)
    ap.add_argument("--up", choices=["resize", "convt", "none"], default="resize",
                    help="ชั้นขยายภาพฝั่ง decoder · none = ไม่ลดไม่ขยาย (ไม่ใช่ AE จริง ใช้ไล่หาต้นเหตุ)")
    ap.add_argument("--n-calib", type=int, default=200)
    ap.add_argument("--n-test", type=int, default=3)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    model = build(a.opset, a.up)
    onnx_path = out / "k1_ae.onnx"
    onnx.save(model, onnx_path)

    calib = out / "calib"
    calib.mkdir(exist_ok=True)
    for f in calib.glob("*.bin"):
        f.unlink()
    for i in range(a.n_calib):
        fake_spectrum_image()[None, :, :].tofile(calib / ("c%03d.bin" % i))   # CHW float32

    kmodel = out / "k1_ae.kmodel"
    cmd = [a.ncc, "compile", str(onnx_path), str(kmodel), "-i", "onnx", "-t", "k210",
           "--dataset", str(calib), "--dataset-format", "raw", "--input-mean", "0", "--input-std", "1"]
    print("RUN", " ".join(cmd))
    r = subprocess.run(cmd, capture_output=True, text=True)
    print(r.stdout[-4000:])
    print(r.stderr[-2000:], file=sys.stderr)
    if r.returncode != 0 or not kmodel.exists():
        sys.exit("ncc ล้ม (exit %d)" % r.returncode)

    # คำตอบอ้างอิงจาก onnxruntime · ป้อนค่าที่ปัดเป็น 8 บิตแล้ว (บอร์ดเห็นแค่พิกเซล 0..255)
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    tests = []
    for _ in range(a.n_test):
        px = np.round(fake_spectrum_image() * 255).astype(np.uint8)
        y = sess.run(None, {"input": (px.astype(np.float32) / 255.0)[None, None]})[0][0, 0]
        tests.append({"px": px.tolist(), "ref": [round(float(v), 5) for v in y.ravel()]})
    (out / "k1_tests.json").write_text(json.dumps({"h": H, "w": W, "tests": tests}))
    # ไฟล์ข้อมูลสำหรับวางเข้า REPL ก่อน kpu_k1_board.py (MaixPy ไม่มี json ที่โหลดไฟล์ใหญ่ได้สะดวก)
    lines = ["H = %d" % H, "W = %d" % W, "TESTS = ["]
    for t_ in tests:
        flat = [v for row in t_["px"] for v in row]
        lines.append("  (%s," % flat)
        lines.append("   %s)," % t_["ref"])
    lines.append("]")
    (out / "k1_board_data.py").write_text("\n".join(lines) + "\n")
    print("K1_BUILD_OK kmodel=%d bytes ref_range=%.3f..%.3f" % (
        kmodel.stat().st_size, min(min(t["ref"]) for t in tests), max(max(t["ref"]) for t in tests)))


if __name__ == "__main__":
    main()
