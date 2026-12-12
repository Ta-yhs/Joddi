import type { TranslationDictionary } from "./en.ts";

export const th: TranslationDictionary = {
  common: {
    appName: "Joddi Lite",
    simulatedBanner: "Simulated - no real money (ระบบจำลอง ไม่ใช่เงินจริง)",
    loading: "กำลังโหลด...",
    retry: "ลองใหม่",
    cancel: "ยกเลิก",
    confirm: "ยืนยัน",
    back: "ย้อนกลับ",
    save: "บันทึก",
  },
  nav: {
    accounts: "บัญชี",
    transact: "ทำรายการ",
    history: "ประวัติ",
    aiAssistant: "ผู้ช่วย AI",
    profile: "โปรไฟล์",
    admin: "แอดมิน",
  },
  auth: {
    login: "เข้าสู่ระบบ",
    register: "สมัครสมาชิก",
    logout: "ออกจากระบบ",
    adminWebOnlyTitle: "กรุณาใช้งานผ่าน Web Admin Console",
    adminWebOnlyBody:
      "เครื่องมือสำหรับผู้ดูแลระบบ (ย้อนรายการ, กระทบยอดบัญชี และดู Audit Log) รองรับการใช้งานบนเว็บไซต์เท่านั้น",
  },
  accountStatus: {
    ACTIVE: "ใช้งานปกติ",
    FROZEN: "ถูกระงับชั่วคราว",
    CLOSED: "ปิดบัญชีแล้ว",
  },
  transactionType: {
    DEPOSIT: "ฝากเงินจำลอง",
    WITHDRAWAL: "ถอนเงินจำลอง",
    TRANSFER: "โอนเงิน",
    REVERSAL: "ย้อนรายการ",
    FEE: "ค่าธรรมเนียม",
    INTEREST: "ดอกเบี้ยรับ",
  },
  transactionStatus: {
    PENDING: "รอดำเนินการ",
    PROCESSING: "กำลังประมวลผล",
    COMPLETED: "สำเร็จ",
    FAILED: "ไม่สำเร็จ",
    REVERSED: "ย้อนรายการแล้ว",
  },
  category: {
    FOOD: "อาหาร",
    TRANSPORT: "เดินทาง",
    SHOPPING: "ช้อปปิ้ง",
    BILLS: "บิลและค่าสาธารณูปโภค",
    SALARY: "เงินเดือน",
    TRANSFER: "โอนเงิน",
    OTHER: "อื่นๆ",
  },
  ai: {
    title: "ผู้ช่วยวิเคราะห์การเงิน AI",
    readOnlyBadge: "อ่านข้อมูลเท่านั้น (Read-Only)",
    toolsUsed: "เครื่องมือที่ใช้",
    dataPeriod: "ช่วงเวลาข้อมูล",
    fallbackNotice: "แสดงผลโดยตรงจากข้อมูลที่คำนวณและตรวจสอบจากระบบหลังบ้าน",
  },
};
