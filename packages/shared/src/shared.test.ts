import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { formatTimestamp } from "./datetime.ts";
import { getErrorMessage, isApiErrorEnvelope } from "./errors.ts";
import { getDictionary } from "./i18n/index.ts";
import { compareAmounts, formatMoney, validateAmountString } from "./money.ts";

describe("@finora/shared money helpers", () => {
  it("validates currency minor units without float math", () => {
    assert.deepEqual(validateAmountString("250000", "LAK"), {
      valid: true,
      normalized: "250000",
    });
    assert.deepEqual(validateAmountString("250000.5", "LAK"), {
      valid: false,
      reason: "INVALID_PRECISION",
    });
    assert.deepEqual(validateAmountString("125.5", "USD"), {
      valid: true,
      normalized: "125.50",
    });
    assert.deepEqual(validateAmountString("125.555", "THB"), {
      valid: false,
      reason: "INVALID_PRECISION",
    });
    assert.deepEqual(validateAmountString("0", "USD"), {
      valid: false,
      reason: "NON_POSITIVE",
    });
  });

  it("formats currency strings with grouping and exact precision", () => {
    assert.equal(formatMoney("2500000", "LAK"), "2,500,000 LAK");
    assert.equal(formatMoney("1234.5", "THB"), "1,234.50 THB");
    assert.equal(formatMoney("99.99", "USD", { showSymbol: true }), "$99.99");
    assert.equal(compareAmounts("100.00", "99.99"), 1);
  });
});

describe("@finora/shared errors, datetime, and i18n", () => {
  it("maps Finora error codes to en and th messages", () => {
    assert.match(getErrorMessage("INSUFFICIENT_FUNDS", "en"), /Insufficient balance/);
    assert.match(getErrorMessage("INSUFFICIENT_FUNDS", "th"), /ยอดเงินคงเหลือไม่เพียงพอ/);
    assert.equal(
      isApiErrorEnvelope({
        error: { code: "LIMIT_EXCEEDED", message: "Exceeded" },
        request_id: "550e8400-e29b-41d4-a716-446655440000",
        timestamp: "2026-11-26T00:00:00Z",
      }),
      true,
    );
  });

  it("formats UTC timestamps into Asia/Vientiane cleanly", () => {
    const formatted = formatTimestamp("2026-11-25T05:00:00Z", {
      timezone: "Asia/Vientiane",
      locale: "en",
    });
    assert.match(formatted, /12:00/);
  });

  it("provides bilingual dictionaries containing the Simulated banner", () => {
    assert.match(getDictionary("en").common.simulatedBanner, /Simulated/);
    assert.match(getDictionary("th").common.simulatedBanner, /Simulated/);
  });
});
