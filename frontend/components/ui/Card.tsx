"use client";

import * as m from "framer-motion/m";
import type { HTMLMotionProps } from "framer-motion";
import { cn } from "@/lib/cn";
import { cardHover } from "@/lib/motion";

interface CardProps extends HTMLMotionProps<"div"> {
  /** Lift on hover. Only for cards that lead somewhere. */
  interactive?: boolean;
}

export function Card({ interactive = false, className, ...props }: CardProps) {
  return (
    <m.div
      {...props}
      whileHover={interactive ? cardHover : undefined}
      className={cn("border border-line bg-surface-raised text-ink", className)}
    />
  );
}
