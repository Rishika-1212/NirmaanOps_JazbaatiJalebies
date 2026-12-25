'use client';

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { ApiError } from '@/lib/api/client';
import { usePreferences } from '@/lib/api/hooks';
import type { Locale } from '@/lib/api/types';
import { translate, type TranslateValues } from '@/lib/i18n/cockpit';

export type Overlay =
  | { kind: 'math'; traceId: string }
  | { kind: 'assumptions' }
  | { kind: 'help'; voice: boolean }
  | { kind: 'preferences' }
  | { kind: 'invariants' }
  | { kind: 'notices' }
  | { kind: 'whatsapp' };

interface Toast {
  id: number;
  tone: 'ok' | 'problem';
  text: string;
}

interface CockpitContextValue {
  overlay: Overlay | null;
  open: (overlay: Overlay) => void;
  close: () => void;
  toasts: Toast[];
  notify: (tone: Toast['tone'], text: string) => void;
}

const CockpitContext = createContext<CockpitContextValue | null>(null);

export function useCockpit(): CockpitContextValue {
  const value = useContext(CockpitContext);
  if (!value) throw new Error('useCockpit needs CockpitProvider.');
  return value;
}

export function CockpitProvider({ children }: { children: ReactNode }) {
  const [client] = useState(
    () => new QueryClient({
      defaultOptions: {
        queries: {
          staleTime: 3_000,
          // A failed query is retried by its timer or its button. Without this,
          // every component that mounts to show the error would ask again.
          retryOnMount: false,
          retry: (count, error) => count < 2 && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
        },
      },
    }),
  );
  const [overlay, setOverlay] = useState<Overlay | null>(null);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const nextId = useRef(0);
  const timers = useRef(new Set<ReturnType<typeof setTimeout>>());
  useEffect(() => {
    const active = timers.current;
    return () => active.forEach(clearTimeout);
  }, []);

  const notify = useCallback((tone: Toast['tone'], text: string) => {
    const id = ++nextId.current;
    setToasts((current) => [...current.slice(-2), { id, tone, text }]);
    const timer = setTimeout(() => {
      timers.current.delete(timer);
      setToasts((current) => current.filter((toast) => toast.id !== id));
    }, tone === 'ok' ? 4_000 : 8_000);
    timers.current.add(timer);
  }, []);
  const close = useCallback(() => setOverlay(null), []);
  const value = useMemo(
    () => ({ overlay, open: setOverlay, close, toasts, notify }),
    [overlay, close, toasts, notify],
  );
  return (
    <QueryClientProvider client={client}>
      <CockpitContext.Provider value={value}>{children}</CockpitContext.Provider>
    </QueryClientProvider>
  );
}

/** `t('Approve')`: the English text is the key and the fallback. */
export function useT(): { t: (text: string, values?: TranslateValues) => string; locale: Locale } {
  const { locale } = usePreferences().preferences;
  const t = useCallback((text: string, values?: TranslateValues) => translate(text, locale, values), [locale]);
  return { t, locale };
}

/** One wording for every failed request, so no screen invents its own. */
export function useErrorText(): (error: unknown) => string {
  const { t } = useT();
  return useCallback((error: unknown) => {
    if (!(error instanceof ApiError)) return t('Something went wrong. Please try again.');
    if (error.status === 0) return t('No connection to the server.');
    if (error.status === 401) return t('Your session has ended. Please sign in again.');
    if (error.status === 403) return t('Your role cannot do this.');
    if (error.status === 409) return t('This changed while you were looking at it. The latest version is now shown.');
    if (error.status >= 500) return t('The server could not answer. Please try again.');
    return error.message;
  }, [t]);
}
