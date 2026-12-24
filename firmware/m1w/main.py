# main.py — M1W เปิดไฟแล้วรัน relay เอง ไม่ต้องต่อโน้ตบุ๊ก (W3 แบบติดตั้งจริง)
#
# ลงบอร์ด: test_scripts/m1w/m1w_files.py put (ดู firmware/m1w/README.md)
# ต้นฉบับโรงงาน: /flash/main_factory.py บนบอร์ด · firmware/m1w/factory_backup/main.py ใน git
#
# ลำดับตอนเปิดไฟ: boot.py (ของโรงงาน) กะพริบ LED ~10 s → main.py นี้ → relay.run() วนไปเรื่อยๆ
#
# ทางหนี (โค้ดเราทำบอร์ดค้างตั้งแต่บูต / อยากได้ REPL ว่างๆ):
#   เสียบไฟก่อน แล้ว**กดปุ่ม BOOT ค้างระหว่างที่ LED กะพริบ** จนกะพริบหยุด → ไม่รัน relay ค้างที่ REPL
#   🚨 อย่ากด BOOT ค้างตั้งแต่ก่อนเสียบไฟ: IO16 คือขาเลือกโหมดบูตของ K210 → เข้าโหมดแฟลช (ISP) ไม่รัน MaixPy เลย
# หยุดจากโน้ตบุ๊ก: Ctrl+C (m1w_run.py · m1w_files.py · maix_probe.py ส่งให้เอง)
#
# relay ล้ม (exception) → พิมพ์สาเหตุ รอ 5 s แล้วเริ่มใหม่
#   ไม่ใช้ machine.reset() เพราะเคยเจอ: soft reset แล้วสลับ WIFI_EN = บอร์ดค้างทั้งตัว (⬜ ยังไม่รู้ว่ารีเซ็ตแบบนี้ปลอดภัยไหม)
# ⚠️ ไม่มี watchdog ใน MaixPy v0.5.0 → ถ้าค้างจริง (ไม่ใช่ exception) ต้องถอดสายเสียบใหม่

import time
from Maix import GPIO
from fpioa_manager import fm
from board import board_info


# อ่านปุ่ม BOOT (IO16) ครั้งเดียวตอนบูต · True = กดอยู่ (ใช้เป็นทางหนีไม่ให้ relay เริ่ม)
def boot_key_held():
    fm.register(board_info.BOOT_KEY, fm.fpioa.GPIOHS2, force=True)
    k = GPIO(GPIO.GPIOHS2, GPIO.IN, GPIO.PULL_UP)
    return k.value() == 0      # กด = ต่อลงกราวด์


# กดปุ่มค้างอยู่ → ไม่เริ่ม relay ปล่อย REPL ว่างให้ใช้งาน
if boot_key_held():
    print('M1W: BOOT key held -> relay NOT started, REPL is free')
else:
    import relay
    n = 0
    # วนรัน relay ตลอดไป: กลับมาที่นี่ได้เฉพาะตอน relay ล้ม (exception) หรือ Ctrl+C
    while True:
        try:
            print('M1W: relay start #%d' % n)
            relay.run()
        except KeyboardInterrupt:      # Ctrl+C จากโน้ตบุ๊ก → ออกจากวน ไปที่ REPL
            print('M1W: stopped by Ctrl+C')
            break
        except Exception as e:         # error อื่น → พิมพ์สาเหตุ พัก 5 s แล้วเริ่มใหม่
            print('M1W: relay crashed:', repr(e), '-> restart in 5 s')
            time.sleep(5)
        n += 1
