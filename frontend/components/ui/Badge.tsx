import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

type Tone = "neutral" | "safe" | "warn" | "danger" | "accent";

const dots: Record<Tone, string> = {
  neutral: "bg-ink-soft",
  safe: "bg-safe-emerald",
  warn: "bg-warn-amber",
  danger: "bg-danger-crimson",
  accent: "bg-primary-coral",
};

interface BadgeProps {
  tone?: Tone;
  className?: string;
  children: ReactNode;
}

/** The dot carries the colour and the words stay in ink, so both stay legible. */
export function Badge({ tone = "neutral", className, children }: BadgeProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 border border-ink/20 px-2 py-0.5 text-xs font-medium text-ink",
        className,
      )}
    >
      <span aria-hidden="true" className={cn("size-1.5 shrink-0 rounded-full", dots[tone])} />
      {children}
    </span>
  );
}
