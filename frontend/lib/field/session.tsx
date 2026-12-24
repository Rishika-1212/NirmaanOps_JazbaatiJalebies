'use client';

import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import {
  createContext, useCallback, useContext, useEffect, useMemo, useState, useSyncExternalStore, type ReactNode,
} from 'react';
import { ApiError, apiRequest } from '@/lib/api/client';
import { POLL_INTERVAL_MS, useIsLive, useRealtime } from '@/lib/api/realtime';
import type { FieldContext, Locale, Preferences } from '@/lib/api/types';
import { listDrafts, readFieldContext, saveFieldContext, subscribeDrafts, type Draft } from '@/lib/offline/db';
import { isSyncSignedOut, startSyncEngine, subscribeSignedOut } from '@/lib/offline/sync';

const LOCALE_KEY = 'nirmaanops-field-locale';

type FieldPreferences = Pick<Preferences, 'auto_speak' | 'hands_free' | 'vad_threshold' | 'voice_speed'>;
const DEFAULTS: FieldPreferences = { auto_speak: true, hands_free: false, vad_threshold: 0.3, voice_speed: 1 };

export type FieldSessionState = 'loading' | 'ready' | 'signed_out' | 'unavailable';

interface FieldSession {
  state: FieldSessionState;
  context: FieldContext | null;
  locale: Locale;
  setLocale: (locale: Locale) => void;
  preferences: FieldPreferences;
  drafts: Draft[];
  /** False until the phone's storage has been read once. */
  draftsLoaded: boolean;
  online: boolean;
  /** Drafts are waiting but the session has ended. */
  syncSignedOut: boolean;
  reload: () => void;
}

const SessionContext = createContext<FieldSession | null>(null);

export function useFieldSession(): FieldSession {
  const session = useContext(SessionContext);
  if (!session) throw new Error('useFieldSession needs FieldProvider.');
  return session;
}

function readStoredLocale(): Locale | null {
  try {
    const value = localStorage.getItem(LOCALE_KEY);
    return value === 'mr' || value === 'hi' || value === 'en' ? value : null;
  } catch {
    return null;
  }
}

function storeLocale(locale: Locale): void {
  try {
    localStorage.setItem(LOCALE_KEY, locale);
  } catch {
    // Private mode: the choice lasts for this visit.
  }
}

function subscribeOnline(listener: () => void): () => void {
  window.addEventListener('online', listener);
  window.addEventListener('offline', listener);
  return () => {
    window.removeEventListener('online', listener);
    window.removeEventListener('offline', listener);
  };
}

/** Falls back to the copy on the phone when the server cannot be reached. */
async function loadContext(): Promise<FieldContext> {
  try {
    const context = await apiRequest<FieldContext>('/field/context', { timeoutMs: 8_000 });
    await saveFieldContext(context).catch(() => undefined);
    return context;
  } catch (error) {
    if (error instanceof ApiError && (error.status === 0 || error.status >= 500)) {
      const stored = await readFieldContext().catch(() => null);
      if (stored) return stored;
    }
    throw error;
  }
}

function registerServiceWorker(): void {
  if (!('serviceWorker' in navigator) || process.env.NODE_ENV !== 'production') return;
  void navigator.serviceWorker
    .register('/sw.js')
    .then(() => navigator.serviceWorker.ready)
    .then((registration) => {
      const urls = performance
        .getEntriesByType('resource')
        .map((entry) => entry.name)
        .filter((url) => url.includes('/_next/static/'));
      registration.active?.postMessage({ type: 'CACHE_SHELL', urls });
    })
    .catch(() => undefined);
}

export function FieldProvider({ children }: { children: ReactNode }) {
  const [client] = useState(
    () => new QueryClient({
      // `always`: queries fall back to the phone's own copy while offline.
      defaultOptions: { queries: { networkMode: 'always', retry: 1, staleTime: 5_000 } },
    }),
  );
  useEffect(registerServiceWorker, []);
  return (
    <QueryClientProvider client={client}>
      <SessionGate>{children}</SessionGate>
    </QueryClientProvider>
  );
}

function SessionGate({ children }: { children: ReactNode }) {
  const live = useIsLive();
  const online = useSyncExternalStore(subscribeOnline, () => navigator.onLine, () => true);
  const syncSignedOut = useSyncExternalStore(subscribeSignedOut, isSyncSignedOut, () => false);
  const [locale, setLocaleState] = useState<Locale>('mr');
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [draftsLoaded, setDraftsLoaded] = useState(false);

  const query = useQuery({
    queryKey: ['field_context'],
    queryFn: loadContext,
    refetchInterval: live ? false : POLL_INTERVAL_MS,
  });
  const context = query.data ?? null;
  const ownerId = context?.user_id ?? null;
  useRealtime(ownerId !== null && online);

  const preferences = useQuery({
    queryKey: ['preferences'],
    queryFn: ({ signal }) => apiRequest<Preferences>('/preferences', { signal }),
    enabled: ownerId !== null && online,
    staleTime: 60_000,
  });

  // The phone's own choice wins, so the language is right before any network.
  useEffect(() => {
    const stored = readStoredLocale();
    if (stored) setLocaleState(stored);
    else if (preferences.data) {
      setLocaleState(preferences.data.locale);
      // Kept, so the next start without a network is in the same language.
      storeLocale(preferences.data.locale);
    }
  }, [preferences.data]);
  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  const setLocale = useCallback((next: Locale) => {
    setLocaleState(next);
    storeLocale(next);
    void apiRequest('/preferences', { method: 'PATCH', body: { locale: next } }).catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!ownerId) return;
    let disposed = false;
    const load = (): void => {
      void listDrafts(ownerId)
        .then((next) => {
          if (disposed) return;
          setDrafts(next);
          setDraftsLoaded(true);
        })
        .catch(() => {
          if (!disposed) setDraftsLoaded(true);
        });
    };
    load();
    const unsubscribe = subscribeDrafts(load);
    const stopEngine = startSyncEngine(ownerId);
    return () => {
      disposed = true;
      unsubscribe();
      stopEngine();
    };
  }, [ownerId]);

  const { refetch, error, isPending } = query;
  const state: FieldSessionState = context
    ? 'ready'
    : isPending
      ? 'loading'
      : error instanceof ApiError && (error.status === 401 || error.status === 403)
        ? 'signed_out'
        : 'unavailable';

  const value = useMemo<FieldSession>(
    () => ({
      state, context, locale, setLocale,
      preferences: { ...DEFAULTS, ...preferences.data },
      drafts, draftsLoaded, online, syncSignedOut,
      reload: () => void refetch(),
    }),
    [state, context, locale, setLocale, preferences.data, drafts, draftsLoaded, online, syncSignedOut, refetch],
  );
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}
