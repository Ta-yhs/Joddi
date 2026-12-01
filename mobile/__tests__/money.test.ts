import { formatMoney, validateAmountString } from "@joddi/shared";

describe("@joddi/shared money formatting & validation in mobile runtime", () => {
  it("formats LAK with 0 minor units and USD/THB with 2 minor units without float drift", () => {
    expect(formatMoney("250000", "LAK")).toBe("250,000 LAK");
    expect(formatMoney("250000", "LAK", { showSymbol: true, showCode: true })).toBe("₭250,000 LAK");
    expect(formatMoney("125.5", "USD")).toBe("125.50 USD");
    expect(formatMoney("999999999999.99", "THB", { showSymbol: true, showCode: true })).toBe(
      "฿999,999,999,999.99 THB",
    );
    expect(formatMoney("-45.20", "USD", { signed: true })).toBe("-45.20 USD");
    expect(formatMoney("45.20", "USD", { signed: true })).toBe("+45.20 USD");
  });

  it("validates currency minor-unit precision and rejects invalid amounts", () => {
    expect(validateAmountString("150000", "LAK")).toEqual({ valid: true, normalized: "150000" });
    expect(validateAmountString("150000.5", "LAK")).toEqual({
      valid: false,
      reason: "INVALID_PRECISION",
    });

    expect(validateAmountString("1,250.5", "THB")).toEqual({ valid: true, normalized: "1250.50" });
    expect(validateAmountString("10.123", "USD")).toEqual({
      valid: false,
      reason: "INVALID_PRECISION",
    });

    expect(validateAmountString("", "THB")).toEqual({ valid: false, reason: "EMPTY" });
    expect(validateAmountString("0", "USD")).toEqual({ valid: false, reason: "NON_POSITIVE" });
    expect(validateAmountString("-50", "THB")).toEqual({ valid: false, reason: "INVALID_FORMAT" });
    expect(validateAmountString("12.34.56", "USD")).toEqual({
      valid: false,
      reason: "INVALID_FORMAT",
    });
  });
});
