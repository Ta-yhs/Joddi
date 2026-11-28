import type { HTMLAttributes } from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium whitespace-nowrap",
  {
    variants: {
      variant: {
        neutral: "bg-elevated text-muted border border-line",
        credit: "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border border-emerald-500/25",
        debit: "bg-rose-500/15 text-rose-600 dark:text-rose-400 border border-rose-500/25",
        warn: "bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/25",
        info: "bg-sky-500/15 text-sky-700 dark:text-sky-300 border border-sky-500/25",
        ai: "bg-ai/20 text-fg border border-ai/40 dark:text-ai",
      },
    },
    defaultVariants: {
      variant: "neutral",
    },
  },
);

export interface BadgeProps
  extends HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}
