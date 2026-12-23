# K1 ฝั่งบอร์ด: โหลด kmodel จาก /flash · ป้อนภาพขาวดำ 32x8 · เทียบผล KPU กับคำตอบของ onnxruntime
# วาง k1_board_data.py (สร้างโดย kpu_k1_build.py) ก่อนไฟล์นี้:
#   python -I m1w_run.py COM5 D:/ACER/COOP/kpu-tools/k1/k1_board_data.py kpu_k1_board.py --call "k1()" --until K1_DONE --timeout 60
# ห้ามเขียนคำที่ m1w_run.py ใช้ตัดสินว่าวางไม่ผ่านในไฟล์นี้ (ดูคอมเมนต์ใน m1w_run.py)
import gc
import time
import image
import KPU as kpu


def _cmp(out, ref):
    n = len(ref)
    if len(out) != n:
        return 'len_mismatch %d vs %d' % (len(out), n)
    mx = 0.0
    s = 0.0
    for a, b in zip(out, ref):
        d = abs(a - b)
        s += d
        if d > mx:
            mx = d
    ma = sum(out) / n
    mb = sum(ref) / n
    sab = saa = sbb = 0.0
    for a, b in zip(out, ref):
        sab += (a - ma) * (b - mb)
        saa += (a - ma) ** 2
        sbb += (b - mb) ** 2
    corr = sab / ((saa * sbb) ** 0.5) if saa > 0 and sbb > 0 else 0.0
    return 'max %.4f mean %.4f corr %.5f' % (mx, s / n, corr)


def _image(px):
    img = image.Image(size=(W, H)).to_grayscale()
    k = 0
    for y in range(H):
        for x in range(W):
            img.set_pixel(x, y, px[k])
            k += 1
    img.pix_to_ai()
    return img


def k1(path='/flash/k1_ae.kmodel', loops=20):
    gc.collect()
    print('mem_start', gc.mem_free())
    try:
        task = kpu.load(path)
    except Exception as e:
        print('K1 load FAIL', type(e).__name__, e)
        print('K1_DONE')
        return
    print('loaded', task)
    try:
        print('netinfo', kpu.netinfo(task))
    except Exception as e:
        print('netinfo FAIL', type(e).__name__, e)
    try:
        kpu.set_outputs(task, 0, W, H, 1)
        print('set_outputs ok')
    except Exception as e:
        print('set_outputs FAIL', type(e).__name__, e)
    for i, t in enumerate(TESTS):
        px, ref = t
        try:
            img = _image(px)
            fmap = kpu.forward(task, img)
            out = fmap[:]
            print('K1_TEST', i, 'n', len(out), 'first', [round(v, 4) for v in out[:4]], _cmp(out, ref))
            # ถ้าลำดับไม่ตรง (เช่นบอร์ดคืนแบบคอลัมน์ก่อน) สหสัมพันธ์แบบนี้จะสูงกว่าแบบตรง
            tr = [ref[y * W + x] for x in range(W) for y in range(H)]
            print('K1_TEST', i, 'as_transposed', _cmp(out, tr))
            del fmap
        except Exception as e:
            print('K1_TEST', i, 'FAIL', type(e).__name__, e)
    try:
        img = _image(TESTS[0][0])
        kpu.forward(task, img)
        t0 = time.ticks_us()
        for _ in range(loops):
            kpu.forward(task, img)
        dt = time.ticks_diff(time.ticks_us(), t0)
        print('K1_TIME forward_us %d (mean of %d)' % (dt // loops, loops))
        t0 = time.ticks_us()
        for _ in range(loops):
            _image(TESTS[0][0])
        print('K1_TIME build_image_us %d' % (time.ticks_diff(time.ticks_us(), t0) // loops))
    except Exception as e:
        print('K1_TIME FAIL', type(e).__name__, e)
    kpu.deinit(task)
    gc.collect()
    print('mem_end', gc.mem_free())
    print('K1_DONE')
