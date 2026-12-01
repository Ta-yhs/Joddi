import { IdempotencyController } from "@/features/transact/idempotency";

describe("IdempotencyController lifecycle (FR-TXN-002 / IDEM-1..5)", () => {
  it("generates one key for a confirmed payload and reuses it across retries", () => {
    let seq = 0;
    const ctrl = new IdempotencyController(() => `uuid-${++seq}`);

    const key1 = ctrl.lockForConfirm("DEPOSIT:acc-1:500.00");
    expect(key1).toBe("uuid-1");

    // First attempt begins
    expect(ctrl.beginSubmit()).toBe("uuid-1");
    // Double-submit while in-flight is blocked
    expect(ctrl.beginSubmit()).toBeNull();

    // Transient 409 IDEMPOTENCY_IN_FLIGHT retains the exact same key
    const failure = ctrl.completeFailure("IDEMPOTENCY_IN_FLIGHT");
    expect(failure.keyRetained).toBe(true);
    expect(ctrl.getState().key).toBe("uuid-1");

    // Retry reuses uuid-1
    expect(ctrl.beginSubmit()).toBe("uuid-1");
  });

  it("clears the locked key on 422 IDEMPOTENCY_PAYLOAD_MISMATCH so user must re-confirm", () => {
    let seq = 0;
    const ctrl = new IdempotencyController(() => `uuid-${++seq}`);

    ctrl.lockForConfirm("TRANSFER:acc-1:100.00");
    expect(ctrl.beginSubmit()).toBe("uuid-1");

    const failure = ctrl.completeFailure("IDEMPOTENCY_PAYLOAD_MISMATCH");
    expect(failure.keyRetained).toBe(false);
    expect(ctrl.getState().key).toBeNull();
    expect(ctrl.beginSubmit()).toBeNull();

    // Next confirmation gets a fresh UUID
    expect(ctrl.lockForConfirm("TRANSFER:acc-1:150.00")).toBe("uuid-2");
  });

  it("rotates key when payload changes or after successful completion", () => {
    let seq = 0;
    const ctrl = new IdempotencyController(() => `uuid-${++seq}`);

    expect(ctrl.lockForConfirm("payload-A")).toBe("uuid-1");
    // Same fingerprint returns same key
    expect(ctrl.lockForConfirm("payload-A")).toBe("uuid-1");
    // Edited payload generates a new key
    expect(ctrl.lockForConfirm("payload-B")).toBe("uuid-2");

    expect(ctrl.beginSubmit()).toBe("uuid-2");
    ctrl.completeSuccess();
    expect(ctrl.getState()).toEqual({ key: null, fingerprint: null, inFlight: false });
  });
});
