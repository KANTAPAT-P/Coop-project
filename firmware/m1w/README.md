# firmware/m1w — โค้ด MaixPy ของ Sipeed M1W (Maix Dock · K210)

บทบาทของ M1W ในระบบ = **gateway + ตัวประเมิน (Edge AI)**

```
บอร์ดเขียว (อ่านเซ็นเซอร์) ──UART/RS485──► M1W (ประเมิน) ──UART──► ESP32 bridge (WiFi) ──MQTT──► ThingsBoard
```

| ไฟล์ | ขั้น | ทำอะไร | สถานะ |
|---|---|---|---|
| [link.py](link.py) | M2 | คุยกับ ESP32 bridge: `ping()` · `sync_time()` · `send(dict)` · จำเวลาจริงจาก `TIME` ของ ESP32 แล้วใส่ `ts` เอง | ⬜ ทดสอบด้วยไฟล์นี้ (E3 รอบแรกใช้โค้ดชุดเดียวกันที่พิมพ์เข้า REPL ตรงๆ) |
| [send_fake.py](../../test_scripts/m1w/send_fake.py) (อยู่ใน `test_scripts/`) | M2 | ตัวทดสอบ: ส่งค่าปลอม `m1w_seq` · `m1w_fake` ขึ้น ThingsBoard ด้วย `link.py` | เหมือนข้างบน |
| [relay.py](relay.py) | M3 / W3 | รับ `SENS` (ข้อมูลบอร์ดเขียวที่มาทาง ESP-NOW) → ตรวจ `seq` ซ้ำ/หาย/รีเซ็ต + JSON เสีย → แนบสถานะ `m1w_*` ทุก 10 ข้อความหรือเมื่อมีปัญหา → ส่งต่อด้วย `link.py` · `evaluate()` = ที่เสียบของ M5 | ✅ W3 ผ่าน 2026-12-21 (3/3) |
| — | M4 | Modbus master อ่านบอร์ดเขียว + PZEM ทาง RS485 | ⬜ |
| — | M5 | ตัวประเมิน z-score + โหวต + ด่าน k ใน m | ⬜ |

โปรโตคอลบนสาย M1W ↔ ESP32 เขียนไว้ที่เดียว: หัวไฟล์
[firmware/uart_mqtt_bridge/main/app_main.c](../uart_mqtt_bridge/main/app_main.c)

## รันยังไง — ตอนนี้ยังไม่ได้ลงบอร์ด

**โค้ดยังไม่อยู่ใน `/flash` ของ M1W** เพราะบอร์ดเป็นของพี่อีกคน ทุกครั้งที่ทดสอบ
โน้ตบุ๊กจะ "วาง" ไฟล์เข้า REPL ด้วย paste mode แล้วเรียกฟังก์ชัน พอรีเซ็ตบอร์ดก็หายไป
บอร์ดจึงกลับสภาพเดิมทุกครั้ง

```powershell
$py = "D:/esp/.espressif/v6.1/tools/python/v6.1/venv/Scripts/python.exe"
cd test_scripts/m1w
& $py -I m1w_run.py COM5 ../../firmware/m1w/link.py send_fake.py --call "run(5, 201)" --until M2_SUMMARY
```

สคริปต์ทดสอบทั้งหมด (รวม E2/E3 และการไล่ปัญหา ESP8285) อยู่ใน [test_scripts/](../../test_scripts/README.md)

ต่อสายก่อน: M1W IO9 → ESP32 GPIO16 · IO10 ← GPIO17 · GND — GND
ไฟเลี้ยง bridge จากขา **5V ของ M1W → VIN ของ ESP32** ได้ (ใช้อยู่ตั้งแต่ W2) · ห้ามเข้า 3V3 · ห้ามเสียบ USB ของ bridge พร้อมกัน

W3 (relay):
```powershell
& $py -I m1w_run.py COM5 ../../firmware/m1w/link.py ../../firmware/m1w/relay.py --call "run(100)" --until W3_SUMMARY --timeout 130
```

⬜ **ถ้าจะให้ M1W ทำงานเองโดยไม่ต่อโน้ตบุ๊ก** ต้องคัดลอก `link.py` + ไฟล์หลักลง `/flash`
และตั้งเป็น `main.py` → **ขอเจ้าของบอร์ดก่อน** และสำรอง 5 ไฟล์เดิม (hash อยู่ใน
[docs/poc-integration-plan.md](../../docs/poc-integration-plan.md) หัวข้อ 4.1) · ห้ามแตะ `freq.conf`

## ข้อจำกัดของ MaixPy v0.5.0-98 บนบอร์ดนี้ที่กระทบโค้ด

- ไม่มี `umqtt` / TLS → MQTT ให้ ESP32 ทำ (นี่คือเหตุผลหนึ่งที่ใช้ ESP32 bridge)
- ไม่มี `machine.WDT` → ถ้าโค้ดค้างจะไม่รีบูตเอง ⬜ หาทางอื่น
- ไม่มี RTC ที่มีแบต → เวลาจริงมาจาก `TIME` ของ ESP32 (`Link.now_ms()`) · ก่อนได้เวลา ส่งโดยไม่มี `ts`
- มี `ulab` (numpy ย่อ) → ใช้กับตัวประเมิน M5 ได้
- file handle รั่วง่าย → อ่านไฟล์ด้วย `with open()` เสมอ

## ขาที่ห้ามใช้บน M1W

IO0–3 (SPI ของ ESP8285) · IO4/5 (CH340/REPL) · IO6–8 (ESP8285) · IO12–14 (LED) · IO16 (ปุ่ม BOOT)
ESP8285 ในโมดูลใช้ไม่ได้ (เฟิร์มแวร์ AT ตั้งคริสตัลผิด) → `esp8285_off()` ปิดไว้ทุกครั้ง
