export type LanguageCode = "en" | "th";

export type JoddiErrorCode =
  | "INVALID_REQUEST"
  | "AUTH_UNAUTHORIZED"
  | "AUTH_INVALID_CREDENTIALS"
  | "AUTH_TOKEN_REUSE_DETECTED"
  | "AUTH_FORBIDDEN"
  | "AUTH_ACCOUNT_LOCKED"
  | "AUTH_USER_SUSPENDED"
  | "RESOURCE_NOT_FOUND"
  | "EMAIL_ALREADY_EXISTS"
  | "IDEMPOTENCY_IN_FLIGHT"
  | "TRANSACTION_ALREADY_REVERSED"
  | "ACCOUNT_NON_ZERO_BALANCE"
  | "ACCOUNT_INVALID_STATE"
  | "VALIDATION_ERROR"
  | "IDEMPOTENCY_PAYLOAD_MISMATCH"
  | "CURRENCY_MISMATCH"
  | "SAME_ACCOUNT_TRANSFER"
  | "INSUFFICIENT_FUNDS"
  | "LIMIT_EXCEEDED"
  | "MAX_ACCOUNTS_REACHED"
  | "REVERSAL_NOT_ALLOWED"
  | "RATE_LIMIT_EXCEEDED"
  | "MFA_STEP_UP_REQUIRED"
  | "MFA_ENROLLMENT_REQUIRED"
  | "MFA_INVALID_CODE"
  | "MFA_ALREADY_ENABLED"
  | "MFA_NOT_ENABLED"
  | "INVALID_ACTION_TOKEN"
  | "EMAIL_NOT_VERIFIED"
  | "FX_RATE_UNAVAILABLE"
  | "FX_RATE_SLIPPAGE"
  | "BENEFICIARY_ALREADY_EXISTS"
  | "SCHEDULED_TRANSFER_INVALID_STATE"
  | "HOLD_INVALID_STATE"
  | "INTERNAL_SERVER_ERROR"
  | "AI_PROVIDER_UNAVAILABLE";

export interface ApiErrorEnvelope {
  error: {
    code: string;
    message: string;
    details?: Record<string, unknown> | null;
  };
  request_id: string;
  timestamp: string;
}

const ERROR_MESSAGES: Record<JoddiErrorCode, Record<LanguageCode, string>> = {
  INVALID_REQUEST: {
    en: "The request could not be processed. Please check your input.",
    th: "ไม่สามารถประมวลผลคำขอได้ กรุณาตรวจสอบข้อมูลอีกครั้ง",
  },
  AUTH_UNAUTHORIZED: {
    en: "Your session has expired. Please sign in again.",
    th: "เซสชันหมดอายุแล้ว กรุณาเข้าสู่ระบบใหม่อีกครั้ง",
  },
  AUTH_INVALID_CREDENTIALS: {
    en: "Invalid email or password.",
    th: "อีเมลหรือรหัสผ่านไม่ถูกต้อง",
  },
  AUTH_TOKEN_REUSE_DETECTED: {
    en: "Security alert: your session was revoked. Please sign in again.",
    th: "แจ้งเตือนความปลอดภัย: เซสชันของคุณถูกเพิกถอนแล้ว กรุณาเข้าสู่ระบบใหม่",
  },
  AUTH_FORBIDDEN: {
    en: "You do not have permission to perform this action.",
    th: "คุณไม่มีสิทธิ์ดำเนินการรายการนี้",
  },
  AUTH_ACCOUNT_LOCKED: {
    en: "Account temporarily locked after 5 failed login attempts. Please wait 15 minutes.",
    th: "บัญชีถูกล็อกชั่วคราวหลังกรอกรหัสผ่านผิด 5 ครั้ง กรุณารอ 15 นาที",
  },
  AUTH_USER_SUSPENDED: {
    en: "Your account has been suspended.",
    th: "บัญชีผู้ใช้ของคุณถูกระงับการใช้งาน",
  },
  RESOURCE_NOT_FOUND: {
    en: "The requested record was not found.",
    th: "ไม่พบข้อมูลที่ต้องการ",
  },
  EMAIL_ALREADY_EXISTS: {
    en: "This email address is already registered.",
    th: "อีเมลนี้ถูกใช้งานลงทะเบียนแล้ว",
  },
  IDEMPOTENCY_IN_FLIGHT: {
    en: "This transaction is already being processed. Please wait a moment.",
    th: "รายการนี้กำลังดำเนินการอยู่ กรุณารอสักครู่",
  },
  TRANSACTION_ALREADY_REVERSED: {
    en: "This transaction has already been reversed.",
    th: "ธุรกรรมนี้ถูกยกเลิกย้อนรายการไปแล้ว",
  },
  ACCOUNT_NON_ZERO_BALANCE: {
    en: "Account balance must be zero before closing the account.",
    th: "ยอดเงินคงเหลือต้องเป็น 0 ก่อนปิดบัญชี",
  },
  ACCOUNT_INVALID_STATE: {
    en: "This operation is not allowed for the account's current status.",
    th: "ไม่สามารถทำรายการนี้ได้เนื่องจากสถานะบัญชีไม่รองรับ",
  },
  VALIDATION_ERROR: {
    en: "Please check the highlighted fields and try again.",
    th: "ข้อมูลบางส่วนไม่ถูกต้อง กรุณาตรวจสอบแล้วลองใหม่อีกครั้ง",
  },
  IDEMPOTENCY_PAYLOAD_MISMATCH: {
    en: "Transaction details changed for an existing confirmation key. Please review and confirm again.",
    th: "รายละเอียดธุรกรรมเปลี่ยนไปจากคำขอยืนยันเดิม กรุณาตรวจสอบและยืนยันใหม่",
  },
  CURRENCY_MISMATCH: {
    en: "Cross-currency transfers are not supported. Both accounts must use the same currency.",
    th: "ไม่รองรับการโอนข้ามสกุลเงิน บัญชีต้นทางและปลายทางต้องเป็นสกุลเงินเดียวกัน",
  },
  SAME_ACCOUNT_TRANSFER: {
    en: "Source and destination accounts cannot be the same.",
    th: "บัญชีต้นทางและบัญชีปลายทางต้องไม่ซ้ำกัน",
  },
  INSUFFICIENT_FUNDS: {
    en: "Insufficient balance for this transaction.",
    th: "ยอดเงินคงเหลือไม่เพียงพอสำหรับการทำรายการนี้",
  },
  LIMIT_EXCEEDED: {
    en: "This amount exceeds your per-transaction or daily outgoing limit.",
    th: "จำนวนเงินเกินวงเงินต่อรายการหรือวงเงินต่อวัน",
  },
  MAX_ACCOUNTS_REACHED: {
    en: "You can hold up to 5 open accounts at a time.",
    th: "คุณสามารถเปิดบัญชีที่ใช้งานอยู่ได้สูงสุด 5 บัญชี",
  },
  REVERSAL_NOT_ALLOWED: {
    en: "Only completed non-reversal transactions can be reversed.",
    th: "สามารถย้อนรายการได้เฉพาะธุรกรรมที่สำเร็จแล้วเท่านั้น",
  },
  RATE_LIMIT_EXCEEDED: {
    en: "Too many requests. Please wait a moment before trying again.",
    th: "มีการส่งคำขอถี่เกินไป กรุณารอสักครู่แล้วลองใหม่",
  },
  MFA_STEP_UP_REQUIRED: {
    en: "Additional verification (MFA) is required for transactions above this threshold.",
    th: "รายการนี้มียอดเกินเกณฑ์ที่กำหนด กรุณายืนยันรหัส MFA เพิ่มเติม",
  },
  MFA_ENROLLMENT_REQUIRED: {
    en: "Please enable two-factor authentication (TOTP) in Profile before performing transactions above this limit.",
    th: "กรุณาเปิดใช้งานการยืนยันตัวตนสองขั้นตอน (TOTP) ในหน้าโปรไฟล์ก่อนทำรายการที่เกินวงเงินนี้",
  },
  MFA_INVALID_CODE: {
    en: "The verification code or backup code is invalid or expired.",
    th: "รหัสยืนยันหรือรหัสสำรองไม่ถูกต้องหรือหมดอายุแล้ว",
  },
  MFA_ALREADY_ENABLED: {
    en: "Two-factor authentication is already enabled on your account.",
    th: "บัญชีของคุณเปิดใช้งานการยืนยันตัวตนสองขั้นตอนอยู่แล้ว",
  },
  MFA_NOT_ENABLED: {
    en: "Two-factor authentication is not currently enabled.",
    th: "บัญชีของคุณยังไม่ได้เปิดใช้งานการยืนยันตัวตนสองขั้นตอน",
  },
  INVALID_ACTION_TOKEN: {
    en: "This verification or reset link is invalid, expired, or has already been used.",
    th: "ลิงก์หรือโทเคนยืนยันไม่ถูกต้อง หมดอายุ หรือถูกใช้งานไปแล้ว",
  },
  EMAIL_NOT_VERIFIED: {
    en: "Please verify your email address before performing outgoing transfers or withdrawals.",
    th: "กรุณายืนยันอีเมลของคุณก่อนทำรายการโอนหรือถอนเงิน",
  },
  FX_RATE_UNAVAILABLE: {
    en: "No active exchange rate is configured for this currency pair.",
    th: "ไม่พบอัตราแลกเปลี่ยนที่ใช้งานอยู่สำหรับคู่สกุลเงินนี้",
  },
  FX_RATE_SLIPPAGE: {
    en: "The exchange rate changed since your quote. Please review the updated rate and retry.",
    th: "อัตราแลกเปลี่ยนมีการเปลี่ยนแปลง กรุณาตรวจสอบอัตราใหม่และลองอีกครั้ง",
  },
  BENEFICIARY_ALREADY_EXISTS: {
    en: "This recipient account is already saved in your favorites.",
    th: "เลขบัญชีผู้รับนี้ถูกบันทึกไว้ในรายการโปรดแล้ว",
  },
  SCHEDULED_TRANSFER_INVALID_STATE: {
    en: "This scheduled transfer cannot be modified in its current status.",
    th: "ไม่สามารถแก้ไขรายการโอนล่วงหน้านี้ได้ในสถานะปัจจุบัน",
  },
  HOLD_INVALID_STATE: {
    en: "This hold is no longer active and cannot be released or captured.",
    th: "ยอดกันเงินนี้ไม่ได้อยู่ในสถานะใช้งาน จึงไม่สามารถปลดล็อกหรือตัดยอดได้",
  },
  INTERNAL_SERVER_ERROR: {
    en: "An unexpected server error occurred. Please try again later.",
    th: "เกิดข้อผิดพลาดภายในระบบ กรุณาลองใหม่ภายหลัง",
  },
  AI_PROVIDER_UNAVAILABLE: {
    en: "The AI assistant is temporarily unavailable. All banking features remain operational.",
    th: "ผู้ช่วย AI ไม่พร้อมใช้งานชั่วคราว แต่ฟีเจอร์ธนาคารทั้งหมดยังใช้งานได้ตามปกติ",
  },
};

export function isApiErrorEnvelope(value: unknown): value is ApiErrorEnvelope {
  if (typeof value !== "object" || value === null) return false;
  const candidate = value as Record<string, unknown>;
  if (typeof candidate["error"] !== "object" || candidate["error"] === null) return false;
  const err = candidate["error"] as Record<string, unknown>;
  return typeof err["code"] === "string" && typeof err["message"] === "string";
}

export function getErrorMessage(
  code: string | undefined,
  language: LanguageCode = "en",
  fallback?: string,
): string {
  if (code && Object.hasOwn(ERROR_MESSAGES, code)) {
    return ERROR_MESSAGES[code as JoddiErrorCode][language];
  }
  return fallback || ERROR_MESSAGES.INTERNAL_SERVER_ERROR[language];
}

export function extractApiError(
  error: unknown,
  language: LanguageCode,
  fallback?: string,
): { code?: string; message: string; requestId?: string; details?: Record<string, unknown> | null } {
  if (isApiErrorEnvelope(error)) {
    return {
      code: error.error.code,
      message: getErrorMessage(error.error.code, language, error.error.message),
      requestId: error.request_id,
      details: error.error.details,
    };
  }
  if (error instanceof Error) {
    return { message: error.message || fallback || getErrorMessage(undefined, language) };
  }
  return { message: fallback || getErrorMessage(undefined, language) };
}
