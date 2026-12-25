"use client";

import * as m from "framer-motion/m";
import Link from "next/link";
import { cn } from "@/lib/cn";
import { navPillSpring } from "@/lib/motion";

export interface PillItem<Id extends string> {
  id: Id;
  label: string;
  /** Set when the label is in a different language from the page. */
  lang?: string;
  href?: string;
}

interface SlidingPillNavProps<Id extends string> {
  items: ReadonlyArray<PillItem<Id>>;
  activeId: Id;
  /** Names the control for screen readers. */
  label: string;
  onSelect?: (id: Id) => void;
  /** Must be unique among pills on screen together; pass useId() for small controls. */
  layoutId?: string;
  tone?: "coral" | "ink";
  size?: "sm" | "md";
  className?: string;
}

/** Links when items have `href`, otherwise a single-choice button group. */
export function SlidingPillNav<Id extends string>({
  items,
  activeId,
  label,
  onSelect,
  layoutId = "top-nav-pill",
  tone = "coral",
  size = "md",
  className,
}: SlidingPillNavProps<Id>) {
  const content = items.map((item) => {
    const active = item.id === activeId;
    const classes = cn(
      "relative inline-flex items-center justify-center whitespace-nowrap rounded-full font-medium transition-colors duration-150",
      size === "sm" ? "min-h-8 px-2.5 text-xs" : "min-h-10 px-4 text-sm",
      active ? (tone === "coral" ? "text-on-coral" : "text-surface") : "text-ink-soft hover:text-ink",
    );
    const inner = (
      <>
        {active && (
          <m.span
            aria-hidden="true"
            layoutId={layoutId}
            transition={navPillSpring}
            className={cn(
              "absolute inset-0 rounded-full",
              tone === "coral" ? "bg-primary-coral" : "bg-ink",
            )}
          />
        )}
        <span lang={item.lang} className="relative">
          {item.label}
        </span>
      </>
    );
    return item.href ? (
      <Link
        key={item.id}
        href={item.href}
        aria-current={active ? "page" : undefined}
        className={classes}
      >
        {inner}
      </Link>
    ) : (
      <button
        key={item.id}
        type="button"
        aria-pressed={active}
        onClick={() => onSelect?.(item.id)}
        className={classes}
      >
        {inner}
      </button>
    );
  });

  const shell = cn("inline-flex items-center rounded-full border border-ink/20 p-0.5", className);
  return items.some((item) => item.href) ? (
    <nav aria-label={label} className={shell}>
      {content}
    </nav>
  ) : (
    <div role="group" aria-label={label} className={shell}>
      {content}
    </div>
  );
}
