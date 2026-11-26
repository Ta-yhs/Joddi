import { ShieldAlert } from "lucide-react";

/**
 * Persistent simulated environment notice required across all screens and receipts (FR-TXN-004).
 */
export function SimulatedBanner() {
  return (
    <div
      role="status"
      aria-label="Simulated environment notice"
      className="sticky top-0 z-50 flex items-center justify-center gap-2 border-b border-amber-300 bg-amber-50 px-3 py-1.5 text-center text-xs font-medium text-amber-950"
    >
      <ShieldAlert className="h-3.5 w-3.5 shrink-0 text-amber-700" aria-hidden="true" />
      <span>Simulated - no real money</span>
    </div>
  );
}
