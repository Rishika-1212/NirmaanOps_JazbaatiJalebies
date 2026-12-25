export const NAV_LINKS = [
  { id: "platform", href: "#platform" },
  { id: "voice", href: "#voice" },
  { id: "simulator", href: "#simulator" },
  { id: "pricing", href: "#pricing" },
] as const;

/** A booking page if one is configured; otherwise the CTA starts sign-up. */
export const DEMO_URL = process.env.NEXT_PUBLIC_DEMO_URL || null;
