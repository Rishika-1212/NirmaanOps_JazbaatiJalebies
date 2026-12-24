"use client";

import { useSyncExternalStore } from "react";
import { session, type SessionState } from "@/lib/api/client";

export function useSession(): SessionState {
  return useSyncExternalStore(session.subscribe, session.get, session.getServer);
}
