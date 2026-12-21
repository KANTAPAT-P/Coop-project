# firmware/m1w — โค้ด MaixPy ของ Sipeed M1W (Maix Dock · K210)

บทบาทของ M1W ในระบบ = **gateway + ตัวประเมิน (Edge AI)**

```
บอร์ดเขียว (อ่านเซ็นเซอร์) ──UART/RS485──► M1W (ประเมิน) ──UART──► ESP32 bridge (WiFi) ──MQTT──► ThingsBoard
```

| ไฟล์ | ขั้น | ทำอะไร | สถานะ |
|---|---|---|---|
| [link.py](link.py) | M2 | คุยกับ ESP32 bridge: `ping()` · `sync_time()` · `send(dict)` · จำเวลาจริงจาก `TIME` ของ ESP32 แล้วใส่ `ts` เอง | ✅ ใช้จริงใน W2 · W3 · ลง `/flash` แล้ว |
| [send_fake.py](../../test_scripts/m1w/send_fake.py) (อยู่ใน `test_scripts/`) | M2 | ตัวทดสอบ: ส่งค่าปลอม `m1w_seq` · `m1w_fake` ขึ้น ThingsBoard ด้วย `link.py` | เหมือนข้างบน |
| [relay.py](relay.py) | M3 / W3 | รับ `SENS` (ข้อมูลบอร์ดเขียวที่มาทาง ESP-NOW) → ตรวจ `seq` ซ้ำ/หาย/รีเซ็ต + JSON เสีย → **เข้าคิวขาออก** ส่งซ้ำเมื่อ `ERR offline`/ไม่ตอบ (คิว 240 = 2 ชม.) → แนบสถานะ `m1w_*` ตอนส่งสำเร็จ (ทุก 10 ข้อความหรือเมื่อตัวนับเปลี่ยน) · `evaluate()` = ที่เสียบของ M5 | ✅ W3 ผ่าน 2026-12-21 (3/3) · 🆕 คิวส่งซ้ำ: ผ่าน `relay_selftest.py` 10/10 บนโน้ตบุ๊ก ⬜ **ยังไม่ได้ลงบอร์ด** (บนบอร์ดยังเป็นรุ่น W3 crc 4a9e08d6) |
| [main.py](main.py) | ติดตั้ง | เปิดไฟแล้วรัน `relay.run()` วนไป · relay ล้ม = รอ 5 s เริ่มใหม่ · กด BOOT ระหว่าง LED กะพริบ = ไม่รัน (ได้ REPL ว่าง) | ✅ ลง `/flash` 2026-12-21 · เสียบไฟแล้วข้อมูลขึ้น ThingsBoard เองโดยไม่ต่อโน้ตบุ๊ก |
| [factory_backup/](factory_backup/) | — | สำเนา 5 ไฟล์เดิมใน `/flash` ก่อนเขียนทับ (อ่าน 2026-12-21) · คืนสภาพโรงงานได้ด้วย `m1w_files.py put` | ไว้คืนบอร์ดให้เจ้าของ |
| — | M4 | Modbus master อ่านบอร์ดเขียว + PZEM ทาง RS485 | ⬜ |
| — | M5 | ตัวประเมิน z-score + โหวต + ด่าน k ใน m | ⬜ |

โปรโตคอลบนสาย M1W ↔ ESP32 เขียนไว้ที่เดียว: หัวไฟล์
[firmware/uart_mqtt_bridge/main/app_main.c](../uart_mqtt_bridge/main/app_main.c)

## บนบอร์ดตอนนี้ (2026-12-21)

`/flash` = `boot.py` · `Face.py` · `ScanI2C.py` · `freq.conf` (ของเดิม ไม่แตะ) + `link.py` · `relay.py` · `main.py` (ของเรา) + `main_factory.py` (= `main.py` เดิมที่ย้ายชื่อ)

| ไฟล์บนบอร์ด | ขนาด | crc32 |
|---|---:|---|
| `link.py` | 7,708 | 72e2731b |
| `relay.py` | 6,429 | 4a9e08d6 |
| `main.py` | 2,723 | 95cc50c7 |
| `main_factory.py` | 743 | 0213b201 (= `factory_backup/main.py`) |

ลำดับตอนเปิดไฟ: `boot.py` ของโรงงานกะพริบ LED ~10 s → `main.py` ของเรา → relay
**ทดสอบแล้ว 2026-12-21:** ถอดเสียบ M1W โดยโน้ตบุ๊กไม่แตะพอร์ต → ThingsBoard `m1w_rx` เริ่ม 1 ใหม่ · `seq` เดินต่อ (ถึง 137)

⚠️ bridge เลี้ยงด้วย 5V ของ M1W → **ถอดเสียบ M1W = bridge รีบูตด้วย** (`bridge_*` ทั้งหมดนับใหม่ · สถานะ bridge รอบถัดไปมาหลังบูต 5 นาที)

### แก้โค้ดแล้วลงบอร์ดใหม่

```powershell
$py = "D:/esp/.espressif/v6.1/tools/python/v6.1/venv/Scripts/python.exe"
cd test_scripts/m1w
& $py -I m1w_files.py COM5 put ../../firmware/m1w/relay.py /flash/relay.py   # เขียน .tmp → ตรวจ crc32 → rename
& $py -I m1w_files.py COM5 ls
```

- `main.py` รันอยู่ตลอด → `m1w_files.py` / `m1w_run.py` ส่ง Ctrl+C หยุด relay ก่อนเอง แล้วถอดเสียบไฟเพื่อให้รันโค้ดใหม่
- ลองโค้ดแบบไม่ลงบอร์ดยังได้เหมือนเดิม (วางเข้า REPL · หายเมื่อรีเซ็ต):
  ```powershell
  & $py -I m1w_run.py COM5 ../../firmware/m1w/link.py ../../firmware/m1w/relay.py --call "run(100)" --until W3_SUMMARY --timeout 130
  ```
- **คืนสภาพโรงงาน:** `put` ทั้ง 5 ไฟล์จาก `factory_backup/` (ยกเว้น `freq.conf` ที่ไม่เคยเปลี่ยน) แล้วลบ `link.py` · `relay.py` · `main_factory.py`
- 🚨 ห้ามแตะ `freq.conf` (`m1w_files.py` กันไว้) · ❌ ESP8285 ยังห้ามเขียน

สคริปต์ทดสอบทั้งหมด (รวม E2/E3 และการไล่ปัญหา ESP8285) อยู่ใน [test_scripts/](../../test_scripts/README.md)

ต่อสาย: M1W IO9 → ESP32 GPIO16 · IO10 ← GPIO17 · GND — GND
ไฟเลี้ยง bridge จากขา **5V ของ M1W → VIN ของ ESP32** · ห้ามเข้า 3V3 · ห้ามเสียบ USB ของ bridge พร้อมกัน

## ข้อจำกัดของ MaixPy v0.5.0-98 บนบอร์ดนี้ที่กระทบโค้ด

- ไม่มี `umqtt` / TLS → MQTT ให้ ESP32 ทำ (นี่คือเหตุผลหนึ่งที่ใช้ ESP32 bridge)
- ไม่มี `machine.WDT` → ถ้าโค้ดค้างจะไม่รีบูตเอง (`main.py` กันได้แค่ exception) ⬜ หาทางอื่น
- `uhashlib.sha256` ผิดเมื่อข้อมูล ≥ 56 ไบต์ → ใช้ `ubinascii.crc32` ตรวจไฟล์
- ไม่มี RTC ที่มีแบต → เวลาจริงมาจาก `TIME` ของ ESP32 (`Link.now_ms()`) · ก่อนได้เวลา ส่งโดยไม่มี `ts`
- มี `ulab` (numpy ย่อ) → ใช้กับตัวประเมิน M5 ได้
- file handle รั่วง่าย → อ่านไฟล์ด้วย `with open()` เสมอ

## ขาที่ห้ามใช้บน M1W

IO0–3 (SPI ของ ESP8285) · IO4/5 (CH340/REPL) · IO6–8 (ESP8285) · IO12–14 (LED) · IO16 (ปุ่ม BOOT = ขาเลือกโหมดบูต K210 · `main.py` อ่านเป็นทางหนี)
ESP8285 ในโมดูลใช้ไม่ได้ (เฟิร์มแวร์ AT ตั้งคริสตัลผิด) → `esp8285_off()` ปิดไว้ทุกครั้ง
