# 10: Deploy บน Railway

**What to build:** บอทรัน 24 ชม. บน Railway (Hobby) จาก GitHub repo มี Volume mount ที่ `/data` (`DATA_DIR=/data`) ติดตั้ง zbar สำหรับอ่าน QR ตั้ง env vars ทั้งหมดใน Railway และ restart policy ให้รันใหม่อัตโนมัติเมื่อ crash รูปไม่หายหลัง redeploy

**Blocked by:** 01

**Status:** ready-for-human

ต้องเป็นคนทำ เพราะต้องสร้างบัญชีและ credential ภายนอก: บัญชี Railway, Discord app (เปิด Message Content Intent), Google Cloud Service Account + แชร์ Spreadsheet `Expenses`, เติมเครดิต OpenRouter agent เตรียม config ในโค้ดและเช็กลิสต์ขั้นตอนได้

- [ ] Push ไป `main` → Railway deploy อัตโนมัติ
- [ ] ส่งสลิปบน Discord → บันทึกได้จากบอทที่รันบน Railway
- [ ] Redeploy แล้วรูปที่เก็บก่อนหน้ายังอยู่บน Volume
- [ ] ไม่มี secret ใดถูก commit ลง repo
- [ ] Kill process → บอทกลับมาเองภายใน 1 นาที
