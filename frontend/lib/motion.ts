import type { TargetAndTransition, Transition, Variants } from "framer-motion";

/* Locked motion tokens. Everything below them animates transform and opacity only. */

export const navPillSpring = {
  type: "spring",
  stiffness: 460,
  damping: 36,
  mass: 0.8,
} as const satisfies Transition;

export const pageEnter = {
  duration: 0.18,
  ease: [0.22, 1, 0.36, 1],
} as const satisfies Transition;

export const modalEnter = {
  duration: 0.16,
  scaleFrom: 0.97,
} as const;

export const drawerSpring = {
  type: "spring",
  stiffness: 380,
  damping: 32,
} as const satisfies Transition;

export const orbBreathingDuration = 2.8;

export const cardHoverY = -2;

/* Derived presets */

const modalTransition: Transition = { duration: modalEnter.duration, ease: pageEnter.ease };

export const pageVariants: Variants = {
  initial: { opacity: 0, y: 6 },
  enter: { opacity: 1, y: 0, transition: pageEnter },
};

export const modalVariants: Variants = {
  hidden: { opacity: 0, scale: modalEnter.scaleFrom },
  visible: { opacity: 1, scale: 1, transition: modalTransition },
  exit: { opacity: 0, scale: modalEnter.scaleFrom, transition: modalTransition },
};

export const backdropVariants: Variants = {
  hidden: { opacity: 0 },
  visible: { opacity: 1, transition: modalTransition },
  exit: { opacity: 0, transition: modalTransition },
};

export type DrawerSide = "right" | "bottom";

const drawerOffset: Record<DrawerSide, TargetAndTransition> = {
  right: { x: "100%" },
  bottom: { y: "100%" },
};

const drawerRest: Record<DrawerSide, TargetAndTransition> = {
  right: { x: 0 },
  bottom: { y: 0 },
};

export function drawerVariants(side: DrawerSide): Variants {
  return {
    hidden: drawerOffset[side],
    visible: { ...drawerRest[side], transition: drawerSpring },
    exit: { ...drawerOffset[side], transition: pageEnter },
  };
}

export const cardHover: TargetAndTransition = { y: cardHoverY, transition: pageEnter };

export const orbBreathing: TargetAndTransition = {
  scale: [1, 1.08, 1],
  opacity: [0.55, 1, 0.55],
  transition: { duration: orbBreathingDuration, ease: "easeInOut", repeat: Infinity },
};
