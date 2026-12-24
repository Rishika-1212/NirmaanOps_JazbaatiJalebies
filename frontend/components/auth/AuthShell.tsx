"use client";

import { useTranslations } from "next-intl";
import Link from "next/link";
import type { ReactNode } from "react";
import { Crosshair } from "@/components/marketing/blueprint";
import { LanguageSwitcher } from "@/components/ui/LanguageSwitcher";
import { LogoMark } from "@/components/ui/LogoMark";

export function AuthShell({ children }: { children: ReactNode }) {
  const t = useTranslations("common");
  return (
    <div className="flex min-h-svh flex-col bg-surface text-ink">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b rule-dashed px-5 py-4 sm:px-8">
        <Link href="/" className="flex items-center gap-2.5">
          <LogoMark />
          <span className="font-display text-lg font-bold">{t("brand")}</span>
        </Link>
        <LanguageSwitcher />
      </header>
      <main className="grid flex-1 place-items-start justify-items-center px-4 py-8 sm:place-items-center sm:py-14">
        <div className="relative w-full max-w-lg border rule-dashed p-2.5">
          <div className="bg-surface-raised p-5 sm:p-8">{children}</div>
          <Crosshair at="tl" />
          <Crosshair at="tr" />
          <Crosshair at="bl" />
          <Crosshair at="br" />
        </div>
      </main>
    </div>
  );
}
