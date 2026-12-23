# K0: ตรวจว่า MaixPy บน M1W มีอะไรให้ใช้กับ KPU — อ่านอย่างเดียว ไม่โหลดโมเดล ไม่เขียน /flash
# ใช้: python -I m1w_run.py COM5 kpu_k0_check.py --call "k0()" --until K0_DONE --timeout 30
# ห้ามเขียนคำที่ m1w_run.py ใช้ตัดสินว่าวางไม่ผ่านในไฟล์นี้ (ดูคอมเมนต์ใน m1w_run.py)
import gc


def _try(label, fn):
    try:
        print(label, '=', fn())
    except Exception as e:
        print(label, 'FAIL', type(e).__name__, e)


def k0():
    gc.collect()
    print('mem_free_start', gc.mem_free())
    # 1) โมดูล KPU มีฟังก์ชันอะไร (set_outputs มี = น่าจะรับ kmodel V4)
    try:
        import KPU as kpu
        names = [n for n in dir(kpu) if not n.startswith('_')]
        print('KPU_dir', names)
        print('has_set_outputs', 'set_outputs' in names)
    except Exception as e:
        print('KPU_import FAIL', type(e).__name__, e)
    try:
        import Maix
        print('Maix_dir', [n for n in dir(Maix) if not n.startswith('_')])
    except Exception as e:
        print('Maix_import FAIL', type(e).__name__, e)
    # 2) สร้างภาพเล็ก ใส่ค่า แล้วอ่านกลับ: ค่าที่อ่านได้ต่างจากที่ใส่ = ภาพถูกปัดความละเอียด
    import image
    print('image_dir', [n for n in dir(image) if not n.startswith('_')])
    img = None
    try:
        img = image.Image(size=(8, 4))
        print('rgb_size', img.width(), img.height(), 'format', img.format())
    except Exception as e:
        print('rgb_create FAIL', type(e).__name__, e)
    if img is not None:
        for v in ((255, 128, 7), (1, 2, 3), (100, 101, 102)):
            _try('rgb_set_get ' + str(v), lambda v=v: (img.set_pixel(0, 0, v), img.get_pixel(0, 0))[1])
        _try('rgb_pix_to_ai', lambda: img.pix_to_ai())
        _try('rgb_methods_has_pix_to_ai', lambda: 'pix_to_ai' in dir(img))
    # 3) ภาพขาวดำ 1 ช่อง (8 บิต) เป็นทางเลือกที่อาจไม่ถูกปัด
    g = None
    try:
        g = image.Image(size=(32, 4)).to_grayscale()
        print('gray_size', g.width(), g.height(), 'format', g.format())
    except Exception as e:
        print('gray_create FAIL', type(e).__name__, e)
    if g is not None:
        for v in (0, 1, 2, 3, 127, 128, 254, 255):
            _try('gray_set_get ' + str(v), lambda v=v: (g.set_pixel(1, 1, v), g.get_pixel(1, 1))[1])
        _try('gray_pix_to_ai', lambda: g.pix_to_ai())
    try:
        print('fmt_consts', image.RGB565, image.GRAYSCALE)
    except Exception as e:
        print('fmt_consts FAIL', type(e).__name__, e)
    del img, g
    gc.collect()
    print('mem_free_end', gc.mem_free())
    print('K0_DONE')
