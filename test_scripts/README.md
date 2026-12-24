# test_scripts — สคริปต์ทดสอบฮาร์ดแวร์บนโต๊ะ

รวมสคริปต์ที่ใช้ทดสอบทีละข้อต่อของ PoC (โน้ตบุ๊ก · บอร์ดเขียว · M1W · ESP32 bridge · ThingsBoard)
เก็บไว้ให้รันซ้ำได้ และให้เห็นว่าแต่ละขั้นทดสอบอะไรไปแล้ว ผลและข้อสรุปอยู่ใน
[docs/poc-integration-plan.md](../docs/poc-integration-plan.md) หัวข้อ 4

**ต่างจากโค้ดใน `src/` และ `firmware/`** ตรงที่สคริปต์พวกนี้ไม่ได้เป็นส่วนหนึ่งของระบบ
แค่ใช้ตรวจว่าแต่ละชิ้นทำงาน และ**ต้องมีคนต่อสาย + ดูผลเอง** จึงไม่ใช้ชื่อ `tests/`
ซึ่งคนทั่วไปจะเข้าใจว่าเป็น unit test ที่รัน `pytest` แล้วตัดสินผ่าน/ไม่ผ่านเองได้

```
test_scripts/
├── thingsboard/     โน้ตบุ๊ก → ThingsBoard ตรงๆ (ขั้น 0)
├── esp32_bridge/    ESP32 ตัวส่งต่อ UART → MQTT (E1)
├── m1w/             Maix Dock / M1W · ESP8285 · ลิงก์ M1W → ESP32 (M0 · E2 · E3 · M2)
└── vib_node/        ESP32-S3 + ADXL345 · Modbus slave (ขั้น 3)
```

โค้ดที่รันบนบอร์ดจริงอยู่ใน `firmware/` (เช่น [firmware/m1w/link.py](../firmware/m1w/link.py))
ส่วนที่นี่คือตัวทดสอบมัน

## เตรียมเครื่อง — สองโฟลเดอร์ใช้ Python คนละตัว

| โฟลเดอร์ | Python ที่ใช้ | เพราะ |
|---|---|---|
| `thingsboard/` | venv ของโปรเจกต์ (`venv/`) | ต้องการ `paho-mqtt` ซึ่งอยู่ใน `requirements.txt` |
| `esp32_bridge/` · `m1w/` · `vib_node/` | Python ของ ESP-IDF | มี `pyserial` อยู่แล้ว (venv ของโปรเจกต์ไม่มี) |

```powershell
$py = "D:/esp/.espressif/v6.1/tools/python/v6.1/venv/Scripts/python.exe"
cd test_scripts/m1w
& $py -I maix_probe.py COM5
```

`-I` = โหมดแยกตัว: Python ไม่ไปหยิบไฟล์ `.py` แปลกๆ จากโฟลเดอร์ปัจจุบันมา import
· ถ้าส่งผลต่อเข้า pipe/ไฟล์แล้วภาษาไทยเพี้ยน ให้ตั้ง `$env:PYTHONIOENCODING = "utf-8"` ก่อน

### พอร์ตบนโน้ตบุ๊กเครื่องนี้ (เปลี่ยนได้ตามช่อง USB ที่เสียบ)

| พอร์ต | ชิป | VID:PID | อุปกรณ์ |
|---|---|---|---|
| COM5 | CH340 | 1A86:7523 | **Maix Dock หรือ ESP32 DevKit** — ทั้งคู่ใช้ CH340 จึงได้ COM5 เหมือนกัน |
| COM6 | CP210x | 10C4:EA60 | สาย USB-TTL (HW-309) |
| COM3 | CP210x | 10C4:EA60 | บอร์ดเขียว (ESP32 + MPU6050) · เห็นครั้งแรก 2026-12-21 |

ดูพอร์ตที่มีอยู่: `& $py -m serial.tools.list_ports -v`
🚨 **ก่อนรันทุกครั้ง ให้แน่ใจว่า COM5 เป็นบอร์ดที่ตั้งใจ** ใช้ `m1w/maix_probe.py` (ต้องเห็น `>>>`)
หรือ `esp32_bridge/esp32_log.py` (ต้องเห็น log ของ ESP-IDF)
💡 **เลข COM สลับได้ตามช่อง USB → แยกบอร์ด ESP32 ด้วย MAC ที่ฝังในชิป ไม่ใช่เลข COM**: `& $py -m esptool --port COMx read-mac`
(bridge = `80:f3:da:4c:43:44` · บอร์ดเขียว = `ec:e3:34:fb:83:d4`) · ใช้ได้แม้สองบอร์ดเป็นชิป USB รุ่นเดียวกัน

## สคริปต์ — เรียงตามลำดับที่ใช้จริง

| ไฟล์ | ขั้น | ทำอะไร | ต่อสาย | เขียนอะไรลงบอร์ดไหม |
|---|---|---|---|---|
| [thingsboard/tb_send_fake.py](thingsboard/tb_send_fake.py) | 0 | โน้ตบุ๊กส่งค่าปลอมเข้า ThingsBoard ตรงๆ · ตรวจ device · token · dashboard ก่อนมีฮาร์ดแวร์ | ไม่ต้อง | ❌ (ค่าขึ้น ThingsBoard) |
| [thingsboard/tb_verdict_probe.py](thingsboard/tb_verdict_probe.py) | M5 | ส่ง `verdict` ปลอม 8 ข้อความเข้า device ทดลอง `verdict-test` (token `TB_VERDICT_TOKEN`) · ทดสอบ rule chain verdict → alarm: ขึ้น · อัปเดตตัวเดิม · indeterminate/ไม่มี verdict ไม่ clear · normal clear · ✅ 2026-12-22 | ไม่ต้อง | ❌ (ค่าขึ้น ThingsBoard) |
| [thingsboard/tb_gateway_probe.py](thingsboard/tb_gateway_probe.py) | — | โน้ตบุ๊กแกล้งเป็น gateway (device ทดลองที่ติ๊ก Is gateway · token `TB_GW_TOKEN`) · ทดลองว่า activity ของ device ลูกแยกจาก keepalive ของ gateway ไหม · ✅ แยกจริง (2026-12-22) | ไม่ต้อง | ❌ (ค่าขึ้น ThingsBoard) |
| [m1w/maix_probe.py](m1w/maix_probe.py) | M0 | ขั้นแรกเสมอ: หา REPL · เวอร์ชัน MaixPy · ไฟล์ใน `/flash` | USB อย่างเดียว | ❌ |
| [m1w/maix_cmds.py](m1w/maix_cmds.py) + [m1w/maix-cmds/](m1w/maix-cmds/) | M0 · M1 | ส่งคำสั่งจากไฟล์ทีละบรรทัดเข้า REPL | USB อย่างเดียว | ❌ (ดูหมายเหตุไฟล์ 03) |
| [m1w/listen_io6.py](m1w/listen_io6.py) | M1 | แอบฟัง TX ของ 8285 ด้วย CP210x · หาว่าขาไหนคือ IO6 | CP210x RXD → ขาที่สงสัย · GND | ❌ |
| [m1w/listen_boot.py](m1w/listen_boot.py) | M1 | ฟังข้อความบูตของชิป ESP ระหว่างถอดเสียบไฟเอง · บอก boot mode | CP210x RXD → TX ของชิป · GND | ❌ |
| [esp32_bridge/esp32_log.py](esp32_bridge/esp32_log.py) | — | รีเซ็ต ESP32 แล้วอ่าน log บูต กรองบรรทัดเน็ต/MQTT | USB ของ ESP32 | ❌ |
| [esp32_bridge/send_lines.py](esp32_bridge/send_lines.py) | E1 | โน้ตบุ๊กแกล้งเป็น M1W ส่ง JSON เข้า ESP32 bridge · `--bad` ส่งบรรทัดเสียปน | CP210x TXD → GPIO16 · RXD ← GPIO17 · GND | ❌ (ค่าขึ้น ThingsBoard) |
| [esp32_bridge/route_selftest.c](esp32_bridge/route_selftest.c) | — | ทดสอบ `route.c` ของ bridge (แยก `m1w_*` ไป gateway · ที่เหลือไป `fan01`) บนโน้ตบุ๊ก · `clang -std=c11 -Wall -Wextra -o <scratch>/route_selftest.exe route_selftest.c` · 21/21 · ทดสอบสองทางแล้ว (แกล้งพัง 3 แบบ จับได้ทั้งหมด) | ไม่ต้อง | ❌ |
| [m1w/e2_m1w_uart.py](m1w/e2_m1w_uart.py) | E2 | M1W ส่ง/รับ UART1 บน IO9/IO10 · โน้ตบุ๊กเป็นอีกฝั่ง | CP210x RXD → IO9 · GND (แล้วค่อยเพิ่ม TXD → IO10) | ❌ |
| [m1w/e3_m1w_bridge.py](m1w/e3_m1w_bridge.py) | E3 | โค้ดบน M1W (ฝังเป็นสตริงในสคริปต์) ส่ง JSON เข้า ESP32 → ThingsBoard · ตัวที่ใช้ตอน E3 ผ่าน | M1W IO9 → ESP32 GPIO16 · IO10 ← GPIO17 · GND | ❌ (ค่าขึ้น ThingsBoard) |
| [m1w/m1w_run.py](m1w/m1w_run.py) + [m1w/send_fake.py](m1w/send_fake.py) | M2 | วาง [firmware/m1w/link.py](../firmware/m1w/link.py) + `send_fake.py` เข้า REPL (paste mode) แล้วเรียก `run()` · จะแทน `e3_m1w_bridge.py` เมื่อรันผ่านบนบอร์ดแล้ว ⬜ | เหมือน E3 | ❌ ไม่ลง /flash · หายเมื่อรีเซ็ต |
| [m1w/evaluator_selftest.py](m1w/evaluator_selftest.py) | M5 | ทดสอบ `evaluator.py` + การเสียบใน `relay.py` บนโน้ตบุ๊ก: ด่าน k ใน m (เทียบกับ `detector.AlarmGate` 2,000 ลำดับสุ่ม) · ล้างด่านเมื่อ seq กระโดด/ระดับเปลี่ยน/ตรวจไม่ได้ · fs/FIFO/ระดับ → `indeterminate` · โมเดลเสียไม่ crash · ไม่มีคีย์ `m1w_` · 17/17 · `--mutate` แกล้งพัง 12 แบบ ต้องจับได้ทั้งหมด (✅ 12/12) | ไม่ต้อง (venv ของโปรเจกต์ · ใช้ numpy ผ่าน detector) | ❌ |
| [m1w/eval_board_check.py](m1w/eval_board_check.py) | M5 | วาง `evaluator.py` + ไฟล์นี้เข้า REPL ของ M1W (ไม่เขียน /flash) · 13 ข้อย่อจาก selftest + จับเวลา/RAM · `python -I m1w_run.py COM5 ../../firmware/m1w/evaluator.py eval_board_check.py --call "check()" --until EVAL_SUMMARY --timeout 60` · ✅ 13/13 (2026-12-22) · relay หยุด → ถอดเสียบหลังรัน | USB ของ M1W | ❌ |
| [m1w/kpu_k0_check.py](m1w/kpu_k0_check.py) | K0 (KPU) | วางเข้า REPL ของ M1W (ไม่โหลดโมเดล ไม่เขียน /flash) · ฟังก์ชันใน `KPU` · ภาพ RGB/ขาวดำ ใส่ค่าแล้วอ่านกลับ (จับการปัด RGB565) · `python -I m1w_run.py COM5 kpu_k0_check.py --call "k0()" --until K0_DONE --timeout 30` · ✅ รันแล้ว 2026-12-22 · relay หยุด → ถอดเสียบหลังรัน | USB ของ M1W | ❌ |
| [m1w/kpu_k1_build.py](m1w/kpu_k1_build.py) | K1 (KPU) | **รันบนโน้ตบุ๊ก ด้วย venv แยก `D:/ACER/COOP/kpu-tools/venv`** (numpy · onnx · onnxruntime) · สร้าง AE จิ๋ว ONNX → ncc v0.2.0-beta4 → kmodel + คำตอบอ้างอิง + `k1_board_data.py` · `--up none\|resize\|convt` ไว้ไล่ชั้นที่แปลงไม่ผ่าน · ผลลง `D:/ACER/COOP/kpu-tools/k1` (นอก repo) · ✅ ผ่าน 2026-12-23 | — | ❌ |
| [m1w/kpu_k1_board.py](m1w/kpu_k1_board.py) | K1 (KPU) | วาง `k1_board_data.py` + ไฟล์นี้เข้า REPL · โหลด `/flash/k1_ae.kmodel` · เทียบผล KPU กับ onnxruntime + จับเวลา · `python -I m1w_run.py COM5 D:/ACER/COOP/kpu-tools/k1/k1_board_data.py kpu_k1_board.py --call "k1()" --until K1_DONE --timeout 60` · ✅ ผ่าน 2026-12-23 (ตรงกับ onnxruntime corr 0.9999 · forward 0.68 ms) · relay หยุด → ถอดเสียบหลังรัน | USB ของ M1W | ❌ |
| [m1w/relay_selftest.py](m1w/relay_selftest.py) | W3 | ทดสอบตรรกะ `relay.py` บนโน้ตบุ๊ก ด้วย Link ปลอม + นาฬิกาปลอม: เน็ตหาย · ส่งซ้ำ · คิวเต็ม · สถานะไม่หาย · `--mutate` แกล้งปิดการส่งซ้ำแล้วต้องล้ม | ไม่ต้อง (venv ของโปรเจกต์) | ❌ |
| [m1w/m1w_files.py](m1w/m1w_files.py) | ลง /flash | จัดการไฟล์ใน `/flash` ของ K210: `ls` · `crc` · `get` (สำรองลงโน้ตบุ๊ก) · `put` (เขียน `.tmp` → ตรวจ crc32 + ขนาด → rename) · `mv` | USB อย่างเดียว | ✅ **เขียน /flash** · กัน `freq.conf` ไว้ในโค้ด · `mv` ไม่ทับไฟล์ที่มีอยู่ |
| [vib_node/modbus_selftest.c](vib_node/modbus_selftest.c) | 3 (S3) | ทดสอบ `modbus_rtu.c` + `regmap.c` ของ vib_node บนโน้ตบุ๊ก (CRC · FC03/04/16 · exception · float ABCD · unlock · กัน torn write) · `clang -std=c11 -Wall -Wextra -I../../firmware/vib_node/main -o <scratch>/mb_selftest.exe modbus_selftest.c` · 57/57 · แกล้งพัง 4 แบบ จับได้ 4/4 | ไม่ต้อง | ❌ |
| [vib_node/mb_master_probe.py](vib_node/mb_master_probe.py) | 3 (S3) | โน้ตบุ๊กเป็น Modbus master: อ่านบล็อก ก (magic · `test_float`) → เขียน `rot_hint_hz` (`--rot`) → วนอ่านบล็อกการวัด 68 register (ตรวจหัว=ท้าย · ตัวซ้ำ · ตัวนับกระโดด) → บล็อกวินิจฉัย · `--selftest` ไม่ต้องต่ออะไร · ✅ เทียบกับโค้ด slave ตัวจริงผ่าน harness แล้ว · ⬜ ของจริง | CP210x → ตัวแปลง ─A/B/GND─ ตัวแปลง → S3 GPIO17/18 | ❌ (เขียน holding register · ไม่ลง NVS เว้นแต่สั่ง command 1) |

ตัวอย่างคำสั่ง (รันจากโฟลเดอร์ของสคริปต์นั้น)

```powershell
# ขั้น 0 — ใช้ venv ของโปรเจกต์ · ดู payload ก่อนโดยไม่ต่อเน็ต
venv\Scripts\python.exe test_scripts\thingsboard\tb_send_fake.py --dry-run

# E1 — ESP32 bridge
cd test_scripts/esp32_bridge;  & $py -I send_lines.py COM6 --count 5 --period 3 --bad

# E2 — M1W UART1
cd test_scripts/m1w;  & $py -I e2_m1w_uart.py COM5 COM6 --rx

# W1 — บอร์ดเขียว → ESP-NOW → bridge · อ่าน log สองพอร์ตพร้อมกัน แล้วเทียบ seq (bash)
#   $PY -I esp32_log.py COM5 135 > bridge.txt & $PY -I esp32_log.py COM3 135 > green.txt & wait

# W2 — M1W ฟังบรรทัด SENS ที่ bridge ส่งต่อ (bridge แฟลช ESPNOW_FORWARD_TO_LINK 1 · เลี้ยงด้วย 5V จาก M1W ได้)
cd test_scripts/m1w;  & $py -I m1w_run.py COM5 ../../firmware/m1w/link.py listen_sens.py --call "listen(100)" --until W2_SUMMARY --timeout 130

# W3 — M1W ส่งต่อข้อมูลบอร์ดเขียวขึ้น ThingsBoard (relay.py อยู่ใน firmware เพราะเป็นโค้ดใช้จริง)
cd test_scripts/m1w;  & $py -I m1w_run.py COM5 ../../firmware/m1w/link.py ../../firmware/m1w/relay.py --call "run(100)" --until W3_SUMMARY --timeout 130

# ลง /flash — M1W รัน relay เองตอนเปิดไฟ (ทำแล้ว 2026-12-21 · ดู firmware/m1w/README.md)
#   bash ต้องมี MSYS_NO_PATHCONV=1 ไม่งั้น /flash/x กลายเป็น C:/Program Files/Git/flash/x (กับดัก 12)
cd test_scripts/m1w;  & $py -I m1w_files.py COM5 ls
cd test_scripts/m1w;  & $py -I m1w_files.py COM5 get /flash/boot.py ../../firmware/m1w/factory_backup/boot.py
cd test_scripts/m1w;  & $py -I m1w_files.py COM5 put ../../firmware/m1w/relay.py /flash/relay.py

# M2 — M1W ส่งผ่าน ESP32 ด้วย link.py
cd test_scripts/m1w;  & $py -I m1w_run.py COM5 ../../firmware/m1w/link.py send_fake.py --call "run(5, 201)" --until M2_SUMMARY
```

### ไฟล์คำสั่งใน `m1w/maix-cmds/`

| ไฟล์ | ทดสอบอะไร | ผลที่เคยได้ (2026-12-17) |
|---|---|---|
| `01_info.txt` | เวอร์ชัน · ความถี่ CPU · หน่วยความจำ · มี `ulab` ไหม | MaixPy v0.5.0-98 · มี ulab |
| `02_8285_boot.txt` | ข้อความบูตของ ESP8285 + ลอง AT ที่ 115200 | อ่านออกถึง `rf[112]` แล้วเป็นขยะ · AT ได้ขยะ |
| `03_8285_scan.txt` | หลบ baud เพี้ยนด้วย `AT+UART_CUR` แล้วสแกน WiFi | **0 เครือข่ายทุกรอบ** ทั้งมีและไม่มีเสา |
| `04_flash_hash.txt` | hash ไฟล์ใน `/flash` ตรวจว่ามีคนแก้ไหม | ตรงกับที่จดไว้ · ไม่มีโค้ด WiFi |

`02` และ `03` ต้องรันต่อกันใน session เดียว (`03` ใช้ตัวแปร `u` จาก `02`):
`maix_cmds.py` เปิดพอร์ตใหม่ทุกครั้งแต่ไม่รีเซ็ตบอร์ด ตัวแปรใน REPL จึงยังอยู่

## กับดักที่เจอจริงระหว่างทดสอบ

1. **DTR/RTS ต้องต่ำก่อน `open()`** — บน Maix Dock สองขานี้ต่อ RST/BOOT ของ K210 ·
   บน ESP32 DevKit ต่อ EN/GPIO0 · pyserial ยกขึ้นเองตามค่าเริ่มต้น → บอร์ดรีเซ็ตหรือเข้าโหมดแฟลช
   ทุกสคริปต์จึงตั้ง `dtr = rts = False` ก่อนเปิดพอร์ต
2. **TX ต่อ RX ไขว้กันเสมอ** — "TX ของฝั่งหนึ่ง = RX ของอีกฝั่ง" · GND ต้องต่อถึงกันด้วย
   ไม่งั้นสองฝั่งไม่มีระดับอ้างอิงร่วม อ่านได้บ้างไม่ได้บ้าง
3. **ฟังอย่างเดียว = ต่อแค่ RXD + GND** — ไม่ส่งอะไรเข้าบอร์ด ต่อผิดขาก็ไม่เสียหาย
   ต่อ TXD เข้าบอร์ดเฉพาะขาที่ตั้งเป็นขารับแล้วเท่านั้น
4. **ห้ามต่อ 3V3/5V ของ CP210x** — บอร์ดมีไฟจาก USB ของตัวเอง สองแหล่งไฟชนกันได้
5. **REPL รับทีละบรรทัด** — โค้ดหลายบรรทัดต้องห่อด้วย `exec("...\n...")` หรือใช้ paste mode (`m1w_run.py`)
6. **MaixPy: `open()` ได้ ENOENT ทั้งที่ไฟล์มีอยู่** = file handle รั่ว → ใช้ `with open()`
7. **ก่อนทดสอบ WiFi ของ 8285 ให้ถอดเสียบสาย USB** — Ctrl+D แล้วสลับ WIFI_EN ทำให้บอร์ดค้างทั้งตัว
8. **สาย USB-C** — สายชาร์จอย่างเดียวทำให้บอร์ดติดไฟแต่ Windows ไม่เห็นอะไร ·
   สายที่ไฟไม่พอทำให้ได้ error 43 (VID_0000) · เช็คกับมือถือก่อน: ต้องขึ้นถามเรื่องโอนไฟล์
9. **"OK" จาก ESP32 ยังไม่ใช่ "ขึ้น ThingsBoard แล้ว"** — แค่เข้าคิว MQTT · ต้องไปดู Latest telemetry ทุกครั้ง
10. **`m1w_run.py --until` ต้องไม่ใช่คำที่อยู่ใน `--call`** — REPL ทวนคำสั่งกลับมา สคริปต์เห็นคำนั้นในคำที่ทวนแล้วหยุดอ่านทันที ผลหายเงียบๆ
    → ต่อสตริงในโค้ด เช่น `print('PING'+'DONE')` แล้วใช้ `--until PINGDONE` · คำสั่ง `--call` ต้องเป็นบรรทัดเดียว (หลายบรรทัด = SyntaxError)
11. **คอนโซล Windows ภาษาไทยเป็น cp874** พิมพ์ `·` ไม่ได้ → `print` ล้มทั้งสคริปต์ (แก้ใน `m1w_run.py` แล้วด้วย `errors="backslashreplace"`)

12. **Git Bash แปลง path ที่ขึ้นต้นด้วย `/` ให้เงียบๆ** `/flash/boot.py` ที่ส่งเป็นอาร์กิวเมนต์กลายเป็น
    `C:/Program Files/Git/flash/boot.py` ก่อนถึง Python → ใส่ `MSYS_NO_PATHCONV=1` หน้าคำสั่ง หรือรันจาก PowerShell ·
    `m1w_files.py` ปฏิเสธ path ที่ไม่ขึ้นต้นด้วย `/flash/` หรือมี `:` ให้แล้ว
13. 🚨 **`uhashlib.sha256` ของ MaixPy นี้ผิดเมื่อข้อมูลยาว ≥ 56 ไบต์** (ตรวจ 2026-12-21: ยาว 55 ตรงกับ Python · 56 / 63 / 64 / 65 / 128 ไม่ตรง ·
    `sha256(b'abc')` ถูก) = ถูกเฉพาะข้อมูลที่จบในบล็อกเดียว · ค่าที่ได้คงที่ จึงยังใช้ "เทียบบอร์ดกับบอร์ด" ได้ แต่**เทียบกับ hash บนโน้ตบุ๊กไม่ได้**
    → `m1w_files.py` ใช้ `ubinascii.crc32` (ตรงกับ `zlib.crc32`) + ความยาวแทน
14. **ปุ่ม BOOT (IO16) คือขาเลือกโหมดบูตของ K210** กดค้างก่อนเสียบไฟ = เข้าโหมดแฟลช (ISP) ไม่รัน MaixPy ·
    ทางหนีของ `main.py` จึงให้กด**หลัง**เสียบไฟ ระหว่าง LED กะพริบ
15. 🚩 **K210 ค้างทั้งตัว 2 ครั้งใน 2026-12-21** (CH340 ยังอยู่ · Ctrl+C ได้ 0 ไบต์ · ถอดเสียบหาย) ทั้งสองครั้งหลังเปิด/ปิดพอร์ตติดกันหลายรอบ
    ⬜ สมมติฐาน: DTR/RTS กระตุกตอนเปิด/ปิดพอร์ตจนเข้า ISP (ขาเดียวกับกับดัก 1) หรือไฟตกจาก USB พอร์ตเดียว · ยังแยกไม่ได้

## ข้อห้าม

- ❌ ห้ามเขียนเฟิร์มแวร์ลง ESP8285 (ยกเลิกแผนแล้ว 2026-12-17)
- ⚠️ เขียน `/flash` ของ K210 ได้แล้ว (2026-12-21) แต่**สำรองไฟล์เดิมก่อนเสมอ** · ❌ ห้ามแตะ `freq.conf`
- ❌ ห้ามต่อสาย ESP32 เข้า IO6/IO7 ของ M1W (เป็นของ 8285)
- ⚠️ `03_8285_scan.txt` ส่ง `AT+UART_CUR` ซึ่งเป็นค่าชั่วคราว ไม่ลงแฟลชของ 8285 · ถอดไฟแล้วหาย
- 🚨 **โควตา ThingsBoard Free 1M data points/เดือน** — อย่าตั้ง `--count` สูงแล้วปล่อยทิ้ง
- 🚨 token / รหัส WiFi อยู่ใน `secrets/thingsboard.env` และ `firmware/*/main/secrets.h` (ไม่ขึ้น git) · ห้ามคัดลอกมาไว้ในโฟลเดอร์นี้
