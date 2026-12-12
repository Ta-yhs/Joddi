import { describe, expect, it } from "vitest";
import { classifyTransactionForUser, sumAmounts } from "@joddi/shared";

describe("web spending and FX classification", () => {
  it("excludes self-transfers from spending and uses destination FX currency for recipients", () => {
    const owned = new Set(["acc-thb", "acc-usd"]);
    const txns = [
      {
        type: "TRANSFER" as const,
        status: "COMPLETED" as const,
        source_account_id: "acc-thb",
        destination_account_id: "acc-usd",
        amount: "3450.00",
        currency_code: "THB" as const,
        destination_amount: "100.00",
        destination_currency_code: "USD" as const,
      },
      {
        type: "FEE" as const,
        status: "COMPLETED" as const,
        source_account_id: "acc-thb",
        destination_account_id: null,
        amount: "25.00",
        currency_code: "THB" as const,
        destination_amount: null,
        destination_currency_code: null,
      },
      {
        type: "TRANSFER" as const,
        status: "COMPLETED" as const,
        source_account_id: "peer-usd",
        destination_account_id: "acc-thb",
        amount: "10.00",
        currency_code: "USD" as const,
        destination_amount: "345.00",
        destination_currency_code: "THB" as const,
      },
    ];

    const classified = txns.map((t) => classifyTransactionForUser(t, owned));
    expect(classified[0]?.isSelfTransfer).toBe(true);
    expect(classified[0]?.isOutgoingSpending).toBe(false);

    expect(classified[1]?.isOutgoingSpending).toBe(true);
    expect(classified[2]?.isCredit).toBe(true);
    expect(classified[2]?.displayAmount).toBe("345.00");
    expect(classified[2]?.displayCurrency).toBe("THB");

    const usdFee = {
      type: "FEE" as const,
      status: "COMPLETED" as const,
      source_account_id: "acc-usd",
      destination_account_id: null,
      amount: "5.00",
      currency_code: "USD" as const,
      destination_amount: null,
      destination_currency_code: null,
    };

    const spendingAmounts = [...txns, usdFee]
      .map((t) => classifyTransactionForUser(t, owned))
      .filter((c) => c.isOutgoingSpending && c.displayCurrency === "THB")
      .map((c) => c.displayAmount);
    expect(sumAmounts(spendingAmounts, "THB")).toBe("25.00");
  });
});
