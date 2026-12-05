# 12: เปลี่ยนที่เก็บข้อมูลจาก Google Sheets เป็น Supabase

**What to build:** **รายการ**, **หมวด** และ **ความจำร้าน** ถูกเก็บใน Postgres บน Supabase แทน Google Sheets ส่วนการใช้งานบน Discord ยังเหมือนเดิมทุกอย่าง ได้แก่ ส่งรูป ยืนยัน แก้ไข รวมคู่สลิป-ใบเสร็จ กันรายการซ้ำ และ `/today` เจ้าของเปิดดูและแก้ข้อมูลได้จาก Table Editor ของ Supabase

ให้เปลี่ยนเฉพาะ adapter ส่วนตรรกะหลักไม่ต้องแก้ โดยเขียน store ใหม่ที่มีเมธอดชุดเดียวกับ `Sheet` เดิม (`append`, `rows`, `has_row`, `update_tx`, `categories`, `memory_rows`, `remember`) และคืนข้อมูลแถวในรูปเดิม (list ตามลำดับ `COLUMNS`) ทำแบบนี้แล้วเทสต์ของตรรกะหลักทั้งหมดจะยังผ่านโดยไม่ต้องแตะ

**การตัดสินใจ** (ผ่านการตั้งคำถามแล้ว):
- **แทนที่ Sheets ทั้งหมด** เจ้าของแก้ข้อมูลผ่าน Table Editor ของ Supabase กราฟรอ `/chart` ในเฟส 2 ส่วน `/export` เป็น CSV จะเพิ่มก็ต่อเมื่อใช้จริงแล้วต้องทำ pivot
- **รูปยังเก็บบน Volume ของ Railway** การย้ายไป Supabase Storage แยกเป็น ticket ใหม่ถ้าต้องการ
- **key**: บอทใช้ `service_role` จาก env vars เท่านั้น เปิด RLS บนทุกตารางโดยไม่สร้าง policy ใดเลย ทำให้ `anon` เข้าถึงไม่ได้
- **แพ็กเกจฟรี**: ยอมรับว่าจะถูก pause เมื่อไม่มีการใช้งาน 7 วัน ถ้าเชื่อมต่อไม่ได้ บอทต้องตอบว่า "ฐานข้อมูลถูกพัก ให้เข้า dashboard กด Restore" ไม่ทำ job ping
- **ชนิดข้อมูล**: ใช้ชนิดของ Postgres จริง (`date`, `time`, `numeric(12,2)`, `text`) `id` เป็น `text primary key` ใช้ค่าที่ตรรกะหลักสร้าง `created_at` เป็น `timestamptz` ที่แอปส่งมา ไม่ใช้ `default now()`
- **กันซ้ำ**: มี unique index บน `ref_no` เฉพาะแถวที่ไม่ว่าง ถ้าถูกปฏิเสธ บอทตอบข้อความ "รายการซ้ำ" แบบเดียวกับที่บล็อกปกติ ส่วน retry ที่ชน primary key ถือว่าบันทึกสำเร็จแล้ว
- **schema**: ใช้ไฟล์ `supabase/schema.sql` ไฟล์เดียว เจ้าของรันใน SQL Editor ครั้งเดียว ยังไม่ใช้ CLI หรือ migrations
- **ไลบรารี**: ใช้ `supabase` (supabase-py) เรียกแค่ส่วน table query
- **region**: Southeast Asia (Singapore) ส่วน ticket 10 ต้องตั้ง Railway ให้อยู่ region เอเชียด้วย
- **ลบโค้ดของ Sheets ทิ้งทั้งหมด** ได้แก่ class `Sheet`, `gspread` และค่า `GOOGLE_SERVICE_ACCOUNT_JSON` ถ้าต้องการกลับมาใช้ ดูได้จาก git history ส่วน `sheet_date` ยังเก็บไว้ เพราะรับวันที่แบบ ISO ได้
- ไม่ต้องย้ายข้อมูล เพราะยังไม่มีข้อมูลจริงใน Sheets
- **backup**: แพ็กเกจฟรีไม่มี backup อัตโนมัติ เจ้าของยอมรับความเสี่ยงนี้และไม่ทำฟีเจอร์ backup ถ้าต้องการสำรองข้อมูล ให้ Export CSV จาก Table Editor เอง (ticket 13 เรื่อง CSV dump รายวันถูกยกเลิกแล้ว)
- เหตุผลของการเปลี่ยนอยู่ใน `docs/adr/0001-supabase-instead-of-google-sheets.md`

**Blocked by:** None (can start immediately) ใบนี้เปลี่ยนเนื้อหาของ ticket 10 ด้วย เพราะขั้นตอนตั้งค่า Google Service Account จะไม่ต้องใช้แล้ว แต่ต้องตั้งค่า Supabase แทน

**Status:** done (branch `ticket-12`) — โค้ดและเทสต์อัตโนมัติเสร็จแล้ว ข้อที่ยังไม่ติ๊กรอทดสอบกับ Supabase และ Discord จริง

เดิม: ส่วนโค้ดให้ agent ทำได้ แต่มีขั้นตอนที่เจ้าของต้องทำเอง คือสร้าง project ใน org Supabase ของตัวเอง รัน schema และใส่ `SUPABASE_URL` กับ `SUPABASE_SERVICE_ROLE_KEY` ใน `.env`

- [ ] ไฟล์ schema สร้างตาราง `transactions`, `categories` และ `merchant_map` พร้อม RLS และใส่หมวดเริ่มต้น 8 หมวด *(เขียน `supabase/schema.sql` แล้ว ต้องรันใน SQL Editor จริง)*
- [ ] *(ต้องทดสอบกับ Supabase จริง)* ส่งสลิปแล้วยืนยัน ได้ 1 แถวใน `transactions` โดย `date`, `time` และ `amount` เป็นชนิดข้อมูลจริง
- [ ] *(ต้องทดสอบกับ Supabase จริง)* `/today` แสดงยอดตรงกับข้อมูลใน Supabase
- [ ] *(ต้องทดสอบกับ Supabase จริง; การแปล error เป็น "รายการซ้ำ" และการไม่ retry มีเทสต์แล้ว)* ส่งสลิปเดิมซ้ำแล้วถูกบล็อก และ insert ที่มี `ref_no` ซ้ำถูก unique index ปฏิเสธ
- [ ] *(ต้องทดสอบกับ Supabase จริง; การแปลการชน primary key เป็น "saved" มีเทสต์แล้ว)* retry หลัง timeout ไม่เกิดแถวซ้ำ เพราะชน primary key แล้วถือว่าบันทึกสำเร็จ
- [ ] *(ต้องทดสอบกับ Supabase จริง; ลองกับ host ที่ไม่มีอยู่แล้ว ได้ `ConnectError` ซึ่ง handler จับได้)* project ถูก pause หรือเชื่อมต่อไม่ได้ → บอทบอกให้กด Restore ไม่ crash
- [ ] *(ต้องทดสอบกับ Supabase จริง)* ความจำร้าน และการรวมเข้ากับแถวที่บันทึกแล้ว ทำงานกับ Supabase ได้
- [x] เทสต์เดิมของตรรกะหลักผ่านทั้งหมดโดยไม่แก้ไข
- [x] ไม่มี key ใดถูก commit, `.env.example` มีตัวแปรของ Supabase แทนตัวแปรของ Google และเอา `gspread` ออกจาก dependencies
- [x] อัปเดตเอกสารขอบเขต (เป็น suggestion รอเจ้าของกดรับ) และ `GLOSSARY.md` ในส่วนที่พูดถึง Google Sheets
