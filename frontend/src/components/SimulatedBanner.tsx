import { ShieldAlert } from "lucide-react";
import { useI18n } from "@/contexts/I18nContext";

/**
 * Persistent simulated environment notice required across all screens and receipts (FR-TXN-004).
 */
export function SimulatedBanner() {
  const { shared } = useI18n();

  return (
    <div
      role="status"
      aria-label="Simulated environment notice"
      className="sticky top-0 z-50 flex items-center justify-center gap-2 border-b border-amber-500/25 bg-amber-500/10 px-3 py-1.5 text-center text-xs font-medium text-amber-800 backdrop-blur-md dark:border-amber-400/20 dark:bg-[#19150B]/95 dark:text-amber-300"
    >
      <ShieldAlert className="h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" aria-hidden="true" />
      <span>{shared.common.simulatedBanner}</span>
    </div>
  );
}
