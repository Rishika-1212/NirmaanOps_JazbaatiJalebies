import "server-only";
import type { Messages } from "next-intl";
import { cookies, headers } from "next/headers";
import { cache } from "react";
import { LOCALE_COOKIE, resolveLocale, type Locale } from "@/lib/locales";

/** Language and copy for this request, shared by the layout and page metadata. */
export const getRequestMessages = cache(
  async (): Promise<{ locale: Locale; messages: Messages }> => {
    const [cookieStore, headerStore] = await Promise.all([cookies(), headers()]);
    const locale = resolveLocale(
      cookieStore.get(LOCALE_COOKIE)?.value,
      headerStore.get("accept-language"),
    );
    const messages = (await import(`@/messages/${locale}.json`)) as { default: Messages };
    return { locale, messages: messages.default };
  },
);
