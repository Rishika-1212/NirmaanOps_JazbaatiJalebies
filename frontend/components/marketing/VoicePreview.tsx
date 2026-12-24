"use client";

import dynamic from "next/dynamic";
import {
  createContext,
  useCallback,
  useContext,
  useState,
  type ReactNode,
} from "react";

const loadDrawer = () => import("@/components/marketing/VoicePreviewDrawer");
const VoicePreviewDrawer = dynamic(loadDrawer, { ssr: false });

interface VoicePreviewValue {
  open: () => void;
  /** Fetch the drawer's code early, on hover or focus. */
  prepare: () => void;
}

const VoicePreviewContext = createContext<VoicePreviewValue | null>(null);

export function VoicePreviewProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<"idle" | "open" | "closed">("idle");
  const open = useCallback(() => setState("open"), []);
  const close = useCallback(() => setState("closed"), []);
  const prepare = useCallback(() => void loadDrawer().catch(() => undefined), []);
  const [value] = useState(() => ({ open, prepare }));

  return (
    <VoicePreviewContext value={value}>
      {children}
      {state !== "idle" && <VoicePreviewDrawer open={state === "open"} onClose={close} />}
    </VoicePreviewContext>
  );
}

export function useVoicePreview(): VoicePreviewValue {
  const value = useContext(VoicePreviewContext);
  if (!value) throw new Error("useVoicePreview must be used inside VoicePreviewProvider");
  return value;
}
