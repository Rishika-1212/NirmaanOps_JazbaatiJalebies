"use client";

import { useTranslations } from "next-intl";
import { useId } from "react";
import { SlidingPillNav } from "@/components/ui/SlidingPillNav";
import { LOCALE_NAMES, LOCALES, useLocaleSwitch } from "@/lib/i18n";

const items = LOCALES.map((locale) => ({ id: locale, label: LOCALE_NAMES[locale], lang: locale }));

export function LanguageSwitcher({ className }: { className?: string }) {
  const t = useTranslations("common");
  const { locale, setLocale } = useLocaleSwitch();
  const layoutId = useId();
  return (
    <SlidingPillNav
      items={items}
      activeId={locale}
      onSelect={setLocale}
      label={t("language")}
      layoutId={layoutId}
      tone="ink"
      size="sm"
      className={className}
    />
  );
}
