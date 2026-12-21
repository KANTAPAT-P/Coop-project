"""รีเซ็ต ESP32 DevKit แล้วอ่าน log ตอนบูต กรองเฉพาะบรรทัดที่เกี่ยวกับเน็ตและ bridge

ใช้:  python -I esp32_log.py COM5 [วินาที=30]        (พอร์ต CH340 ของ ESP32)

ทำไมไม่ใช้ idf.py monitor: monitor เป็นโปรแกรมโต้ตอบ ต้องกด Ctrl+] ออก
  สคริปต์นี้อ่านตามเวลาที่กำหนดแล้วจบเอง เหมาะกับการเก็บผลไว้เทียบ

รีเซ็ตยังไง: บน DevKit  RTS → ขา EN (รีเซ็ต) · DTR → GPIO0 (โหมดแฟลช)
  กด RTS ขึ้นแป๊บเดียวโดยให้ DTR ต่ำ = รีเซ็ตแล้วบูตปกติ
  ถ้ากดผิดคู่ (DTR ขึ้นพร้อมกัน) ESP32 จะเข้าโหมดดาวน์โหลดแล้วเงียบ — ดูเหมือนเฟิร์มแวร์พัง

บรรทัดที่ดู: link UART (ตั้ง UART2 สำเร็จ) · WiFi/IP · MQTT connected · E (/W ( = error/warning
  ⚠️ log มี MAC address ของบอร์ด อย่าแปะลงที่สาธารณะ
"""
import sys
import time

import serial

port = sys.argv[1]
secs = float(sys.argv[2]) if len(sys.argv) > 2 else 30.0
KEYS = ("bridge", "net", "WiFi", "MQTT", "NTP", "refused", "error",
        "E (", "W (", "link UART", "rst:",
        "espnow", "poc")      # W1: ตัวรับ ESP-NOW บน bridge · ตัวส่งบนบอร์ดเขียว (poc_mpu6050)

s = serial.Serial()
s.port = port
s.baudrate = 115200
s.timeout = 0.2
s.dtr = False
s.rts = False
s.open()
s.rts = True          # EN ต่ำ = ค้างรีเซ็ต
time.sleep(0.15)
s.rts = False         # ปล่อย → บูตปกติ (DTR ต่ำ = GPIO0 สูง)

t0 = time.time()
buf = b""
while time.time() - t0 < secs:
    buf += s.read(4096)
s.close()

for ln in buf.decode("utf-8", "replace").splitlines():
    if any(k in ln for k in KEYS):
        print(ln.encode("ascii", "backslashreplace").decode())
