"use client";

import { NextIntlClientProvider, useTranslations, type Messages } from "next-intl";
import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
  useTransition,
  type ReactNode,
} from "react";
import { ApiError, setRequestLocale } from "@/lib/api/client";
import { LOCALE_COOKIE, type Locale } from "@/lib/locales";

export { formatINR, formatLakh, formatQty } from "@/lib/format";
export { LOCALE_NAMES, LOCALES, type Locale } from "@/lib/locales";

/** Only the active language is in the first response; others load on demand. */
const loaders: Record<Locale, () => Promise<{ default: Messages }>> = {
  en: () => import("@/messages/en.json"),
  mr: () => import("@/messages/mr.json"),
  hi: () => import("@/messages/hi.json"),
  "hi-Latn": () => import("@/messages/hi-Latn.json"),
};

interface LocaleContextValue {
  locale: Locale;
  setLocale: (next: Locale) => void;
  pending: boolean;
}

const LocaleContext = createContext<LocaleContextValue | null>(null);

interface I18nProviderProps {
  initialLocale: Locale;
  initialMessages: Messages;
  children: ReactNode;
}

export function I18nProvider({ initialLocale, initialMessages, children }: I18nProviderProps) {
  const [active, setActive] = useState(() => {
    // Set before children mount, so their first request carries the language.
    if (typeof window !== "undefined") setRequestLocale(initialLocale);
    return { locale: initialLocale, messages: initialMessages };
  });
  const [pending, startTransition] = useTransition();
  const wanted = useRef<Locale>(initialLocale);

  const setLocale = useCallback((next: Locale) => {
    wanted.current = next;
    startTransition(async () => {
      let messages: Messages;
      try {
        messages = (await loaders[next]()).default;
      } catch {
        // Offline before this language was cached: keep the current one.
        return;
      }
      if (wanted.current !== next) return;
      document.cookie = `${LOCALE_COOKIE}=${next}; Path=/; Max-Age=31536000; SameSite=Lax`;
      document.documentElement.lang = next;
      setRequestLocale(next);
      startTransition(() => setActive({ locale: next, messages }));
    });
  }, []);

  const value = useMemo(
    () => ({ locale: active.locale, setLocale, pending }),
    [active.locale, setLocale, pending],
  );

  return (
    <LocaleContext value={value}>
      <NextIntlClientProvider
        locale={active.locale}
        messages={active.messages}
        timeZone="Asia/Kolkata"
      >
        {children}
      </NextIntlClientProvider>
    </LocaleContext>
  );
}

export function useLocaleSwitch(): LocaleContextValue {
  const value = useContext(LocaleContext);
  if (!value) throw new Error("useLocaleSwitch must be used inside I18nProvider");
  return value;
}

/** Turns any thrown value into a line that can be shown or read aloud. */
export function useErrorText(): (error: unknown) => string {
  const t = useTranslations();
  return useCallback(
    (error: unknown) => {
      type Key = Parameters<typeof t>[0];
      const known =
        error instanceof ApiError ? error : new ApiError({ status: 500, fallback: "server" });
      const { key, params } = known.toSpeak((candidate) => t.has(candidate as Key));
      // If the specific backend speak_key has no translation yet, show the safe server message
      // for expected 4xx validation/auth errors rather than hiding it behind a generic line.
      if (
        key.startsWith("speak.fallback.") &&
        known.status >= 400 &&
        known.status < 500 &&
        known.message &&
        !known.message.startsWith("API ")
      ) {
        return known.message;
      }
      // speak_key arrives at runtime, so its message type cannot be known here.
      return (t as (key: string, values: typeof params) => string)(key, params);
    },
    [t],
  );
}
