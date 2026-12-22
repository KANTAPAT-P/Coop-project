# thingsboard — ค่าตั้งที่ export ออกมาจาก ThingsBoard Cloud

บัญชีส่วนตัว (region EU · v4.4.2.1PAAS-EU) · ไม่ใช่ของบริษัท · ⚠️ export ใหม่ก่อนเชื่อไฟล์ในนี้ ไฟล์ไม่ตามการแก้ในหน้าเว็บไปเอง

| ไฟล์ | คืออะไร |
|---|---|
| [rule_chains/root_rule_chain_original.json](rule_chains/root_rule_chain_original.json) | **Root Rule Chain ก่อนแก้** (export 2026-12-22 08:34 · ก่อนต่อโหนด "PdM alarms") · ไว้กู้กลับถ้า Root พัง |

## กู้ Root กลับ

Rule chains → `+` → Import rule chain → เลือกไฟล์ → ตั้งเป็น Root
🚨 Root ที่ใช้อยู่ตอนนี้มีโหนด "rule chain: PdM alarms" เพิ่ม (ต่อจาก Message Type Switch ด้วยเส้น Activity Event / Inactivity Event)
ถ้ากู้จากไฟล์นี้ต้องต่อเส้นนั้นใหม่ · ดู CLAUDE.md หัวข้อ 2 ThingsBoard

⬜ ยังไม่ได้ export rule chain "PdM alarms" และแดชบอร์ด

ตรวจแล้วไม่มี token / credential / UUID ในไฟล์ (2026-12-22) · ก่อนเพิ่มไฟล์ export ใหม่ให้ตรวจแบบเดียวกัน
(โหนด REST API call / integration เก็บ header หรือ key ไว้ใน configuration ได้)
