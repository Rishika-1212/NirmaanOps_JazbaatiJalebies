"use client";

import * as m from "framer-motion/m";
import { AnimatePresence } from "framer-motion";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { cn } from "@/lib/cn";
import { modalVariants } from "@/lib/motion";

interface PopoverProps {
  /** Contents of the trigger button. */
  trigger: ReactNode;
  children: ReactNode;
  align?: "left" | "right";
  className?: string;
}

/** Opens on hover for a mouse, and on tap or Enter for everyone else. */
export function Popover({ trigger, children, align = "left", className }: PopoverProps) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const id = useId();

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  return (
    <div
      ref={root}
      className={cn("relative", className)}
      onPointerEnter={(event) => event.pointerType === "mouse" && setOpen(true)}
      onPointerLeave={(event) => event.pointerType === "mouse" && setOpen(false)}
    >
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={(event) => {
          // A mouse has already opened it by hovering; a click must not close it.
          const byMouse =
            event.detail > 0 && window.matchMedia("(hover: hover) and (pointer: fine)").matches;
          setOpen((current) => byMouse || !current);
        }}
        className="block w-full text-left"
      >
        {trigger}
      </button>
      <div id={id} aria-live="polite">
        <AnimatePresence>
          {open && (
            <m.div
              variants={modalVariants}
              initial="hidden"
              animate="visible"
              exit="exit"
              data-surface="dark"
              className={cn(
                "absolute bottom-full z-10 w-max max-w-64 border border-line bg-surface p-3 text-sm",
                align === "right" ? "right-0 origin-bottom-right" : "left-0 origin-bottom-left",
              )}
            >
              {children}
            </m.div>
          )}
        </AnimatePresence>
      </div>
    </div>
  );
}
