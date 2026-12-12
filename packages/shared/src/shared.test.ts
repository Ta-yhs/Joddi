import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { formatDateOnly, formatTimestamp } from "./datetime.ts";
import { extractApiError, getErrorMessage, isApiErrorEnvelope } from "./errors.ts";
import { classifyTransactionForUser, maskAccountNumber } from "./format.ts";
import { getDictionary } from "./i18n/index.ts";
import { compareAmounts, formatMoney, ratioOfAmounts, sumAmounts, validateAmountString } from "./money.ts";

describe("@joddi/shared money helpers", () => {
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

  it("formats currency strings with grouping, signed values, and Decimal totals", () => {
    assert.equal(formatMoney("2500000", "LAK"), "2,500,000 LAK");
    assert.equal(formatMoney("1234.5", "THB"), "1,234.50 THB");
    assert.equal(formatMoney("99.99", "USD", { showSymbol: true }), "$99.99");
    assert.equal(formatMoney("-12.30", "USD", { signed: true }), "-12.30 USD");
    assert.equal(formatMoney("-0.00", "USD"), "0.00 USD");
    assert.equal(compareAmounts("100.00", "99.99"), 1);
    assert.equal(sumAmounts(["0.10", "0.20", "1000.05"], "USD"), "1000.35");
    assert.equal(ratioOfAmounts("25.00", "100.00"), 0.25);
    assert.equal(ratioOfAmounts("25.00", "0"), 0);
  });
});

describe("@joddi/shared errors, datetime, format, and i18n", () => {
  it("maps Joddi error codes and ignores prototype property keys", () => {
    assert.match(getErrorMessage("INSUFFICIENT_FUNDS", "en"), /Insufficient balance/);
    assert.match(getErrorMessage("INSUFFICIENT_FUNDS", "th"), /ยอดเงินคงเหลือไม่เพียงพอ/);
    assert.match(getErrorMessage("toString", "en"), /unexpected server error/i);
    assert.equal(getErrorMessage("constructor", "en", "Fallback message"), "Fallback message");
    assert.equal(
      isApiErrorEnvelope({
        error: { code: "LIMIT_EXCEEDED", message: "Exceeded" },
        request_id: "550e8400-e29b-41d4-a716-446655440000",
        timestamp: "2026-11-26T00:00:00Z",
      }),
      true,
    );
    assert.deepEqual(
      extractApiError(
        {
          error: { code: "FX_RATE_SLIPPAGE", message: "Changed", details: null },
          request_id: "req-1",
          timestamp: "2026-11-26T00:00:00Z",
        },
        "en",
      ),
      {
        code: "FX_RATE_SLIPPAGE",
        message: "The exchange rate changed since your quote. Please review the updated rate and retry.",
        requestId: "req-1",
        details: null,
      },
    );
  });

  it("formats UTC timestamps and date-only strings without negative-TZ shift", () => {
    const formatted = formatTimestamp("2026-11-25T05:00:00Z", {
      timezone: "Asia/Vientiane",
      locale: "en",
    });
    assert.match(formatted, /12:00/);

    const fallbackWithSeconds = formatTimestamp("2026-11-25T05:00:09Z", {
      timezone: "Invalid/Timezone",
      locale: "en",
      includeSeconds: true,
    });
    assert.match(fallbackWithSeconds, /12:00:09/);

    // Date-only strings must stay on Nov 26 even in UTC-5 (America/New_York)
    const nyDate = formatDateOnly("2026-11-26", { timezone: "America/New_York", locale: "en" });
    assert.match(nyDate, /Nov 26, 2026/);
  });

  it("classifies transfers, FX recipients, self-transfers, fees, and reversals", () => {
    const owned = new Set(["acc-1", "acc-2"]);
    assert.equal(maskAccountNumber("2012345678"), "****5678");

    const fxIncoming = classifyTransactionForUser(
      {
        type: "TRANSFER",
        status: "COMPLETED",
        source_account_id: "other-acc",
        destination_account_id: "acc-1",
        amount: "100.00",
        currency_code: "USD",
        destination_amount: "3450.00",
        destination_currency_code: "THB",
      },
      owned,
    );
    assert.deepEqual(fxIncoming, {
      isCredit: true,
      isSelfTransfer: false,
      isOutgoingSpending: false,
      displayAmount: "3450.00",
      displayCurrency: "THB",
    });

    const selfTransfer = classifyTransactionForUser(
      {
        type: "TRANSFER",
        status: "COMPLETED",
        source_account_id: "acc-1",
        destination_account_id: "acc-2",
        amount: "500.00",
        currency_code: "THB",
      },
      owned,
    );
    assert.equal(selfTransfer.isSelfTransfer, true);
    assert.equal(selfTransfer.isOutgoingSpending, false);

    const feeTxn = classifyTransactionForUser(
      {
        type: "FEE",
        status: "COMPLETED",
        source_account_id: "acc-1",
        destination_account_id: null,
        amount: "25.00",
        currency_code: "THB",
      },
      owned,
    );
    assert.equal(feeTxn.isCredit, false);
    assert.equal(feeTxn.isOutgoingSpending, true);

    const creditReversal = classifyTransactionForUser(
      {
        type: "REVERSAL",
        status: "COMPLETED",
        source_account_id: "other-acc",
        destination_account_id: "acc-1",
        amount: "100.00",
        currency_code: "USD",
      },
      owned,
    );
    assert.equal(creditReversal.isCredit, true);
  });

  it("provides bilingual dictionaries containing the Simulated banner", () => {
    assert.match(getDictionary("en").common.simulatedBanner, /Simulated/);
    assert.match(getDictionary("th").common.simulatedBanner, /Simulated/);
  });
});
