/** Safe to import from server and client. */
export const LOCALES = ["en", "mr", "hi", "hi-Latn"] as const;
export type Locale = (typeof LOCALES)[number];

export const DEFAULT_LOCALE: Locale = "en";
export const LOCALE_COOKIE = "nirmaan_locale";

/** Each language in its own script, so it is findable by someone who reads only that one. */
export const LOCALE_NAMES: Record<Locale, string> = {
  en: "EN",
  mr: "मराठी",
  hi: "हिंदी",
  "hi-Latn": "Hinglish",
};

export function isLocale(value: string | null | undefined): value is Locale {
  return LOCALES.some((locale) => locale === value);
}

/** Saved choice first, then the browser's ordered preferences. */
export function resolveLocale(cookie: string | undefined, acceptLanguage: string | null): Locale {
  if (isLocale(cookie)) return cookie;
  for (const part of (acceptLanguage ?? "").split(",")) {
    const tag = part.split(";")[0]?.trim().toLowerCase() ?? "";
    if (tag.startsWith("hi-latn")) return "hi-Latn";
    const base = tag.split("-")[0];
    if (isLocale(base)) return base;
  }
  return DEFAULT_LOCALE;
}
