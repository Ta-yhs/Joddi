import { useMemo, useState } from "react";
import { compareAmounts, formatMoney, ratioOfAmounts, sumAmounts, type CurrencyCode } from "@joddi/shared";
import { usePrivacy } from "@/contexts/PrivacyContext";

export interface SpendingSlice {
  category: string;
  label: string;
  amountStr: string;
}

const CATEGORY_COLORS: Record<string, string> = {
  FOOD: "#38BDF8",
  BILLS: "#F59E0B",
  SHOPPING: "#A78BFA",
  TRANSPORT: "#10B981",
  TRANSFER: "#3B82F6",
  OTHER: "#94A3B8",
  SALARY: "#C4F82A",
};

export function SpendingDonutChart({
  slices,
  currency,
  totalLabel,
  emptyLabel,
}: {
  slices: SpendingSlice[];
  currency: CurrencyCode;
  totalLabel: string;
  emptyLabel: string;
}) {
  const { maskValue } = usePrivacy();
  const [hovered, setHovered] = useState<string | null>(null);

  const { totalStr, segments } = useMemo(() => {
    const sum = sumAmounts(
      slices.map((s) => s.amountStr),
      currency,
    );
    if (compareAmounts(sum, "0") <= 0) {
      return { totalStr: sum, segments: [] };
    }
    const radius = 58;
    const circumference = 2 * Math.PI * radius;
    let offset = 0;

    const segs = slices.map((s) => {
      const ratio = ratioOfAmounts(s.amountStr, sum);
      const length = ratio * circumference;
      const seg = {
        ...s,
        ratio,
        color: CATEGORY_COLORS[s.category] ?? "#64748B",
        dashArray: `${Math.max(length - 2, 1)} ${circumference}`,
        dashOffset: -offset,
      };
      offset += length;
      return seg;
    });

    return { totalStr: sum, segments: segs };
  }, [slices, currency]);

  if (compareAmounts(totalStr, "0") <= 0 || segments.length === 0) {
    return (
      <div className="flex h-44 items-center justify-center rounded-xl border border-dashed border-line bg-elevated/40 px-4 text-center text-xs text-muted">
        {emptyLabel}
      </div>
    );
  }

  const activeSeg = hovered ? segments.find((s) => s.category === hovered) : null;
  const centerLabel = activeSeg ? activeSeg.label : totalLabel;
  const centerAmount = activeSeg
    ? formatMoney(activeSeg.amountStr, currency, { showSymbol: true, showCode: false })
    : formatMoney(totalStr, currency, {
        showSymbol: true,
        showCode: false,
      });

  return (
    <div className="flex flex-col items-center gap-4 sm:flex-row sm:items-center">
      <div className="relative h-40 w-40 shrink-0">
        <svg viewBox="0 0 150 150" className="h-full w-full -rotate-90" role="img" aria-label={totalLabel}>
          <circle
            cx="75"
            cy="75"
            r="58"
            fill="none"
            stroke="var(--border-subtle)"
            strokeWidth="16"
          />
          {segments.map((seg) => {
            const isDimmed = hovered !== null && hovered !== seg.category;
            return (
              <circle
                key={seg.category}
                cx="75"
                cy="75"
                r="58"
                fill="none"
                stroke={seg.color}
                strokeWidth={hovered === seg.category ? 19 : 16}
                strokeDasharray={seg.dashArray}
                strokeDashoffset={seg.dashOffset}
                strokeLinecap="butt"
                className="cursor-pointer transition-all duration-200"
                style={{ opacity: isDimmed ? 0.35 : 1 }}
                onMouseEnter={() => setHovered(seg.category)}
                onMouseLeave={() => setHovered(null)}
                onClick={() =>
                  setHovered((prev) => (prev === seg.category ? null : seg.category))
                }
              />
            );
          })}
        </svg>
        <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center px-3 text-center">
          <span className="truncate text-[11px] font-medium text-muted">{centerLabel}</span>
          <span className="mt-0.5 text-sm font-bold text-fg tabular-nums">
            {maskValue(centerAmount)}
          </span>
        </div>
      </div>

      <ul className="w-full min-w-0 flex-1 space-y-2">
        {segments.slice(0, 6).map((seg) => {
          const pct = Math.round(seg.ratio * 100);
          const isActive = hovered === seg.category;
          return (
            <li key={seg.category}>
              <button
                type="button"
                onMouseEnter={() => setHovered(seg.category)}
                onMouseLeave={() => setHovered(null)}
                onClick={() =>
                  setHovered((prev) => (prev === seg.category ? null : seg.category))
                }
                className={`flex w-full cursor-pointer items-center justify-between gap-2 rounded-lg px-2 py-1 text-left text-xs transition-colors ${
                  isActive ? "bg-elevated" : "hover:bg-elevated/60"
                }`}
              >
                <span className="flex min-w-0 items-center gap-2">
                  <span
                    className="h-2.5 w-2.5 shrink-0 rounded-full"
                    style={{ backgroundColor: seg.color }}
                  />
                  <span className="truncate font-medium text-fg">{seg.label}</span>
                  <span className="text-muted tabular-nums">{pct}%</span>
                </span>
                <span className="shrink-0 font-semibold text-fg tabular-nums">
                  {maskValue(
                    formatMoney(seg.amountStr, currency, { showSymbol: true, showCode: false }),
                  )}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
