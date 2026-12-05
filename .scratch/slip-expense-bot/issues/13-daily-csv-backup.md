# 13: Backup รายวันเป็น CSV

**What to build:** วันละครั้ง บอท dump ตาราง `transactions`, `categories` และ `merchant_map` จาก Supabase เป็นไฟล์ CSV ลงโฟลเดอร์ `backups/<YYYY-MM-DD>/` ใต้ `DATA_DIR` บน Volume ของ Railway ใบนี้มีเพราะ Supabase แพ็กเกจฟรีไม่มี backup อัตโนมัติ ถ้าข้อมูลถูกลบหรือ project มีปัญหา จะยังกู้คืนข้อมูลจากไฟล์ CSV ล่าสุดได้

**Blocked by:** 12

**Status:** ready-for-agent

- [ ] หลังเที่ยงคืนเวลาไทย มีโฟลเดอร์ของวันนั้นที่มี CSV ครบ 3 ไฟล์ (บอทรันต่อเนื่อง)
- [ ] CSV เปิดใน Excel หรือ Sheets ได้โดยภาษาไทยไม่เพี้ยน (UTF-8 with BOM)
- [ ] เก็บย้อนหลัง 30 วัน โฟลเดอร์ที่เก่ากว่านั้นถูกลบ
- [ ] dump ล้มเหลว (เช่น project ถูก pause) → บอทแจ้งเจ้าของใน Discord ไม่ crash
- [ ] มีคำอธิบายสั้น ๆ ว่าจะกู้คืนจาก CSV เข้า Supabase อย่างไร
