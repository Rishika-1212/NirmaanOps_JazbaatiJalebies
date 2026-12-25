import type { ComponentProps, ReactNode } from "react";
import { cn } from "@/lib/cn";

const corners = {
  tl: "left-0 top-0 -translate-x-1/2 -translate-y-1/2",
  tr: "right-0 top-0 translate-x-1/2 -translate-y-1/2",
  bl: "bottom-0 left-0 -translate-x-1/2 translate-y-1/2",
  br: "bottom-0 right-0 translate-x-1/2 translate-y-1/2",
} as const;

/** The + where two rules cross. Place inside a `relative` box. */
export function Crosshair({ at }: { at: keyof typeof corners }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 13 13"
      width="13"
      height="13"
      className={cn("pointer-events-none absolute z-[1] stroke-ink-soft", corners[at])}
    >
      <path d="M6.5 0v13M0 6.5h13" />
    </svg>
  );
}

/** Page column with the two dashed side rules that run the length of the site. */
export function Frame({ className, children, ...props }: ComponentProps<"div">) {
  return (
    <div className="px-3 sm:px-6">
      <div
        {...props}
        className={cn("relative mx-auto max-w-[1360px] border-x rule-dashed", className)}
      >
        {children}
      </div>
    </div>
  );
}

export function PreviewChip({ children }: { children: ReactNode }) {
  return (
    <span className="eyebrow inline-flex w-fit items-center border border-ink/40 px-2 py-0.5 text-ink">
      {children}
    </span>
  );
}
