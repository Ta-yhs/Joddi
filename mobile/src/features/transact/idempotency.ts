import { useCallback, useRef, useState } from "react";
import { createIdempotencyKey } from "@/api/client";

export interface IdempotencyState {
  key: string | null;
  fingerprint: string | null;
  inFlight: boolean;
}

/**
 * Pure state controller for money-moving idempotency lifecycle (FR-TXN-002 / IDEM-1..5):
 * - Generates one UUID v4 when locking a confirmed payload
 * - Blocks double-submit while inFlight
 * - Reuses the exact same key on retryable errors (network, 5xx, 409 IDEMPOTENCY_IN_FLIGHT)
 * - Invalidates key on payload edit, tab change, 422 IDEMPOTENCY_PAYLOAD_MISMATCH, or success reset
 */
export class IdempotencyController {
  private key: string | null = null;
  private fingerprint: string | null = null;
  private inFlight = false;

  constructor(private readonly generateKey: () => string = createIdempotencyKey) {}

  getState(): IdempotencyState {
    return {
      key: this.key,
      fingerprint: this.fingerprint,
      inFlight: this.inFlight,
    };
  }

  lockForConfirm(payloadFingerprint: string): string {
    if (this.key && this.fingerprint === payloadFingerprint) {
      return this.key;
    }
    this.key = this.generateKey();
    this.fingerprint = payloadFingerprint;
    this.inFlight = false;
    return this.key;
  }

  beginSubmit(): string | null {
    if (this.inFlight || !this.key) {
      return null;
    }
    this.inFlight = true;
    return this.key;
  }

  completeSuccess(): void {
    this.key = null;
    this.fingerprint = null;
    this.inFlight = false;
  }

  completeFailure(errorCode?: string): { keyRetained: boolean } {
    this.inFlight = false;
    if (errorCode === "IDEMPOTENCY_PAYLOAD_MISMATCH" || errorCode === "FX_RATE_SLIPPAGE") {
      this.key = null;
      this.fingerprint = null;
      return { keyRetained: false };
    }
    return { keyRetained: this.key !== null };
  }

  invalidate(): void {
    this.key = null;
    this.fingerprint = null;
    this.inFlight = false;
  }
}

export function useIdempotentTransaction(generateKey: () => string = createIdempotencyKey) {
  const controllerRef = useRef<IdempotencyController | null>(null);
  if (!controllerRef.current) {
    controllerRef.current = new IdempotencyController(generateKey);
  }
  const [state, setState] = useState<IdempotencyState>(() => controllerRef.current!.getState());

  const sync = useCallback(() => {
    setState(controllerRef.current!.getState());
  }, []);

  const lockForConfirm = useCallback(
    (payloadFingerprint: string) => {
      const key = controllerRef.current!.lockForConfirm(payloadFingerprint);
      sync();
      return key;
    },
    [sync],
  );

  const beginSubmit = useCallback(() => {
    const key = controllerRef.current!.beginSubmit();
    sync();
    return key;
  }, [sync]);

  const completeSuccess = useCallback(() => {
    controllerRef.current!.completeSuccess();
    sync();
  }, [sync]);

  const completeFailure = useCallback(
    (errorCode?: string) => {
      const res = controllerRef.current!.completeFailure(errorCode);
      sync();
      return res;
    },
    [sync],
  );

  const invalidate = useCallback(() => {
    controllerRef.current!.invalidate();
    sync();
  }, [sync]);

  return {
    idempotencyKey: state.key,
    inFlight: state.inFlight,
    lockForConfirm,
    beginSubmit,
    completeSuccess,
    completeFailure,
    invalidate,
  };
}
