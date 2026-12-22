# thingsboard — ค่าตั้งที่ export ออกมาจาก ThingsBoard Cloud

บัญชีส่วนตัว (region EU · v4.4.2.1PAAS-EU) · ไม่ใช่ของบริษัท · ⚠️ export ใหม่ก่อนเชื่อไฟล์ในนี้ ไฟล์ไม่ตามการแก้ในหน้าเว็บไปเอง

| ไฟล์ | คืออะไร |
|---|---|
| [rule_chains/root_rule_chain_original.json](rule_chains/root_rule_chain_original.json) | **Root Rule Chain ก่อนแก้** (export 2026-12-22 08:34 · ก่อนต่อโหนด "PdM alarms") · ไว้กู้กลับถ้า Root พัง |
| [rule_chains/pdm_alarms.json](rule_chains/pdm_alarms.json) | rule chain **"PdM alarms"** (export 2026-12-22 13:25) · message type switch → Inactivity Event → create alarm `Inactivity Timeout` (Major) · Activity Event → clear alarm |
| [dashboards/fan01-test_dashboard.json](dashboards/fan01-test_dashboard.json) | แดชบอร์ด PoC (export 2026-12-22 13:33 · ชื่อในเว็บยังเป็น "fan01-test Dashboard") · 7 widget · alias `fan01` + `bridge-01` · ตารางสถานะแยกตาม device (`fs_hz` `fifo_ovf` `dup` อยู่ที่ `fan01` · ถ้าผูกกับ `bridge-01` จะเห็นค่าค้างจากก่อนแยก gateway ไม่มีอะไรเตือน) |

## กู้ Root กลับ

Rule chains → `+` → Import rule chain → เลือกไฟล์ → ตั้งเป็น Root
🚨 Root ที่ใช้อยู่ตอนนี้มีโหนด "rule chain: PdM alarms" เพิ่ม (ต่อจาก Message Type Switch ด้วยเส้น Activity Event / Inactivity Event)
ถ้ากู้จากไฟล์นี้ต้องต่อเส้นนั้นใหม่ · ดู CLAUDE.md หัวข้อ 2 ThingsBoard

## Import กลับ / ย้ายบัญชี

- **PdM alarms:** Import แล้วต้องต่อจาก Root เองด้วยเส้น Activity Event / Inactivity Event (ไฟล์ไม่เก็บเส้นที่ Root ชี้เข้ามา)
  และตั้ง server attribute `inactivityTimeout` (ms) ที่ device เอง ไม่อยู่ในไฟล์
- **แดชบอร์ด:** alias ผูกด้วย **device id** (UUID ของบัญชีนี้) ไม่ใช่ด้วยชื่อ → import เข้าบัญชีอื่น / CE ที่ตั้งเอง
  alias จะชี้ device ที่ไม่มีอยู่ **widget ว่างเงียบๆ** ต้องเข้าไปเลือก device ใหม่ทุก alias

ตรวจแล้ว (2026-12-22): ไม่มี token / credential · Root กับ PdM alarms ไม่มี UUID · แดชบอร์ดมี UUID ของ device/alias/widget
(ไม่ใช่ความลับ ใช้ไม่ได้ถ้าไม่มีสิทธิ์เข้าบัญชี) · ก่อนเพิ่มไฟล์ export ใหม่ให้ตรวจแบบเดียวกัน
(โหนด REST API call / integration เก็บ header หรือ key ไว้ใน configuration ได้)
