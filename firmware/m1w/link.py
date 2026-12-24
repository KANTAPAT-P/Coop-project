# link.py — M1W (MaixPy) คุยกับ ESP32 ตัวส่งต่อ ผ่าน UART
#
# สาย:  M1W IO9 (TX) -> ESP32 GPIO16 · M1W IO10 (RX) <- ESP32 GPIO17 · GND ร่วม · 115200 8N1
# โปรโตคอล (แหล่งเดียว): หัวไฟล์ firmware/uart_mqtt_bridge/main/app_main.c
#   M1W ส่ง JSON หนึ่งก้อนต่อบรรทัด -> ESP32 ตอบ "OK <n>" หรือ "ERR <เหตุผล>"
#   "PING" -> "PONG" · "TIME?" -> "TIME <ms>" · ESP32 ส่ง TIME เองทุก 60 s
#   ESP32 ส่ง "SENS <json>" เมื่อได้ข้อมูลจากบอร์ดเขียวทาง ESP-NOW (W2/W3) -> เก็บเข้าคิว self.sens
#
# ทำไมเวลา (ts) มาจาก M1W ไม่ใช่ปล่อยให้ ESP32 ใส่:
#   เวลาที่ถูกคือ "ตอนวัด" ไม่ใช่ "ตอนส่ง" — วันที่ M1W ประเมินหน้าต่างเสร็จแล้วค่อยส่ง
#   สองเวลานี้ห่างกันได้ · M1W ไม่มี RTC จึงจำเวลาจาก TIME ของ ESP32 แล้วนับต่อด้วย ticks_ms
#
# ใช้ได้ทั้งแบบวางผ่าน REPL (test_scripts/m1w/m1w_run.py) และแบบคัดลอกลง /flash
# ลง /flash แล้ว 2026-12-21 (ได้รับอนุญาต) คู่กับ relay.py + main.py → M1W รันเองตอนเปิดไฟ

import time
import ujson
from fpioa_manager import fm
from machine import UART
from Maix import GPIO
from board import board_info

TX_PIN = 9
RX_PIN = 10
BAUD = 115200
SENS_MAX = 20     # คิว SENS ค้างได้กี่บรรทัด (มาทุก 30 s · 20 = 10 นาที) · เต็มแล้วทิ้งตัวเก่าสุด + นับ n_sens_drop


def esp8285_off():
    # ปิด WiFi ในโมดูล (ใช้ไม่ได้ เพราะเฟิร์มแวร์ AT ตั้งคริสตัลผิด) กันมันพ่นขยะ
    fm.register(board_info.WIFI_EN, fm.fpioa.GPIOHS1, force=True)
    GPIO(GPIO.GPIOHS1, GPIO.OUT).value(0)


# Link = ช่องคุยกับ ESP32 bridge หนึ่งสาย
#   _poll()     อ่าน UART → ตัดเป็นบรรทัด (แยก SENS เข้าคิว · จำ TIME)
#   wait()      รอคำตอบที่ขึ้นต้นด้วยคำที่ต้องการ
#   send_line() ส่ง JSON หนึ่งบรรทัดแล้วรอ OK/ERR · pop_sens() หยิบข้อมูลบอร์ดเขียวที่ค้าง
class Link:
    # เปิด UART1 บนขา tx/rx แล้วล้างขยะที่อาจค้างในสายตอนเพิ่งเปิดไฟ
    def __init__(self, tx=TX_PIN, rx=RX_PIN, baud=BAUD):
        # FPIOA ของ K210: ฟังก์ชัน UART1 ไปลงขาไหนก็ได้ (ห้าม IO4-8 ดูเหตุผลใน README)
        fm.register(tx, fm.fpioa.UART1_TX, force=True)
        fm.register(rx, fm.fpioa.UART1_RX, force=True)
        self.u = UART(UART.UART1, baud, timeout=200, read_buf_len=4096)
        # ⬜ สมมติฐาน (2026-12-21 ยังไม่ได้พิสูจน์): ครั้งแรกหลังเปิดไฟ ขา TX เปลี่ยนจาก GPIO เป็น UART ตอน register
        # อาจมีไบต์ขยะไปค้างในบัฟเฟอร์บรรทัดของ bridge → คำสั่งแรก ("PING") ถูกต่อท้ายขยะ ได้ ERR แทน PONG
        # ส่ง '\n' ปิดบรรทัดขยะนั้นทิ้ง (bridge ตอบ ERR หรือไม่ตอบ) แล้วล้างคำตอบก่อนคำสั่งจริง
        self.u.write('\n')
        time.sleep_ms(100)
        self.u.read()
        self.buf = b''
        self.time_ms = 0      # เวลาจริงล่าสุดที่ ESP32 บอก (ms UTC) · 0 = ยังไม่รู้
        self.time_tick = 0    # ticks_ms ตอนได้เวลานั้นมา
        self.n_sent = 0
        self.n_ok = 0
        self.n_err = 0
        self.last = []        # คำตอบของบรรทัดล่าสุด ไว้ดูตอนไล่ปัญหา
        self.sens = []        # payload จาก "SENS <json>" (bytes ไม่รวมคำนำหน้า) รอให้ผู้เรียกหยิบไป
        self.n_sens_drop = 0

    def _poll(self):
        # อ่านของที่เข้ามา ตัดเป็นบรรทัด · จับ TIME ไว้ทุกครั้งที่ผ่านมา ไม่ว่ากำลังรออะไรอยู่
        x = self.u.read()
        if x:
            self.buf += x
        out = []
        # วนตัดบรรทัดที่ครบ ('\n') ออกจากบัฟเฟอร์ทีละบรรทัด · ส่วนที่ยังไม่ครบค้างไว้รอรอบหน้า
        while b'\n' in self.buf:
            line, self.buf = self.buf.split(b'\n', 1)
            line = line.strip()
            if not line:                       # บรรทัดว่าง → ข้าม
                continue
            if line.startswith(b'SENS '):      # ข้อมูลบอร์ดเขียว → เข้าคิว self.sens
                # แยกเข้าคิวเสมอ ไม่ส่งคืนใน out — ไม่งั้น SENS ที่มาระหว่าง send() รอ OK จะถูกกลืนหาย
                self.sens.append(line[5:])
                if len(self.sens) > SENS_MAX:      # คิวเต็ม → ทิ้งตัวเก่าสุด
                    self.sens.pop(0)
                    self.n_sens_drop += 1
                continue
            if line.startswith(b'TIME '):      # เวลาจริงจาก bridge → จำไว้คู่กับ ticks ตอนนี้
                try:
                    self.time_ms = int(line[5:])
                    self.time_tick = time.ticks_ms()
                except ValueError:             # ตัวเลขเสีย → ไม่เปลี่ยนเวลาเดิม
                    pass
            out.append(line)                   # คำตอบอื่น (OK / ERR / PONG / TIME) ส่งคืนให้ผู้รอ
        return out

    def wait(self, ms, want=None):
        # รอคำตอบไม่เกิน ms · ถ้าให้ want (ทูเพิลของคำขึ้นต้น) จะหยุดทันทีที่เจอ
        got = []
        t0 = time.ticks_ms()
        # วนจนหมดเวลา: อ่านบรรทัดใหม่ทุก 10 ms
        while time.ticks_diff(time.ticks_ms(), t0) < ms:
            for ln in self._poll():
                got.append(ln)
                # เจอคำตอบที่รออยู่ → กลับทันที ไม่ต้องรอจนหมดเวลา
                if want and any(ln.startswith(w) for w in want):
                    return got
            time.sleep_ms(10)
        return got

    def pop_sens(self):
        # หยิบ payload จากบอร์ดเขียวที่ค้างอยู่ทั้งหมด (ตามลำดับที่มา) · ว่าง = []
        self._poll()
        got, self.sens = self.sens, []
        return got

    # ทดสอบสาย: ส่ง PING ต้องได้ PONG ภายใน 0.5 s
    def ping(self):
        self._poll()
        self.u.write('PING\n')
        return b'PONG' in self.wait(500, (b'PONG',))

    # ขอเวลาจริงจาก bridge (TIME?) แล้วคืนเวลาปัจจุบัน (0 = bridge ยังไม่รู้เวลา)
    def sync_time(self):
        self.u.write('TIME?\n')
        self.wait(500, (b'TIME',))
        return self.now_ms()

    def now_ms(self):
        # 0 = ยังไม่รู้เวลา (ESP32 ยังไม่ได้ NTP) -> ส่งโดยไม่มี ts ให้ ESP32 ใส่แทน
        if not self.time_ms:
            return 0
        return self.time_ms + time.ticks_diff(time.ticks_ms(), self.time_tick)

    def send_line(self, msg):
        # ส่ง JSON หนึ่งบรรทัดที่ประกอบแล้ว · คืนผลสี่แบบ ให้ผู้เรียกตัดสินว่าจะส่งซ้ำไหม
        #   'ok'       ESP32 ตอบ OK = เข้าคิว MQTT ของ ESP32 แล้ว (ยังไม่ใช่ ThingsBoard ตอบรับ)
        #   'offline'  ERR offline = ESP32 ยังไม่ได้ต่อ MQTT · ส่งซ้ำทีหลังได้
        #   'timeout'  ไม่ตอบใน 1 s (สายหลุด / ESP32 ไม่ได้รัน bridge / OK หายกลางทาง) · ส่งซ้ำได้
        #   'rejected' ERR อื่น (json / long) = บรรทัดนี้ผิดเอง ส่งซ้ำก็ผิดเหมือนเดิม
        self.u.write(msg + '\n')
        self.n_sent += 1
        self.last = self.wait(1000, (b'OK', b'ERR'))
        # ไล่คำตอบที่ได้ หา OK หรือ ERR ตัวแรก
        for ln in self.last:
            if ln.startswith(b'OK'):
                self.n_ok += 1
                return 'ok'
            if ln.startswith(b'ERR'):
                self.n_err += 1
                return 'offline' if b'offline' in ln else 'rejected'
        self.n_err += 1                        # ไม่มีทั้ง OK และ ERR ภายใน 1 s
        return 'timeout'

    def send(self, values, ts=None):
        # ส่ง telemetry หนึ่งชุด (dict) · คืน True เมื่อ ESP32 ตอบ OK (ไม่ส่งซ้ำเอง — relay.py ทำ)
        if ts is None:
            ts = self.now_ms()
        if ts:                                 # รู้เวลา → ห่อเป็น {"ts":..,"values":..}
            msg = ujson.dumps({'ts': ts, 'values': values})
        else:
            msg = ujson.dumps(values)
        return self.send_line(msg) == 'ok'
