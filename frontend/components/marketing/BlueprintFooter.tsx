"use client";

import { useTranslations } from "next-intl";
import Image from "next/image";
import Link from "next/link";
import { Frame } from "@/components/marketing/blueprint";
import { NAV_LINKS } from "@/components/marketing/nav-links";
import { LanguageSwitcher } from "@/components/ui/LanguageSwitcher";
import { LogoMark } from "@/components/ui/LogoMark";

const linkClass = "inline-flex min-h-10 items-center text-ink transition-colors hover:text-primary-coral hover:underline hover:underline-offset-4";

/** Decorative customer-supplied skyline, intentionally outside the reading order. */
function CitySkyline() {
  return (
    <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 bottom-full h-[13rem] overflow-hidden sm:h-[15.5rem]">
      <Image
        src="/media/footer/skyline1.jpeg"
        alt=""
        fill
        sizes="100vw"
        className="origin-top scale-y-[1.08] object-fill mix-blend-multiply"
      />
    </div>
  );
}

export function BlueprintFooter() {
  const t = useTranslations("footer");
  const header = useTranslations("header");
  const common = useTranslations("common");
  return (
    <footer data-surface="light" className="bg-surface pt-[17rem] sm:pt-[20.5rem]">
      <div data-surface="dark" className="relative bg-black">
        <CitySkyline />
        <Frame className="border-x-0 px-4 py-10 sm:px-10 sm:py-12">
          <div className="flex flex-col justify-between gap-10 md:flex-row">
            <div>
              <p className="flex items-center gap-2.5 font-display text-lg font-bold">
                <LogoMark />
                {common("brand")}
              </p>
              <p className="mt-3 max-w-xs text-ink-soft">{t("tagline")}</p>
              <LanguageSwitcher className="mt-6" />
            </div>
            <nav aria-label={t("nav")} className="grid grid-cols-2 gap-x-14">
              <ul>
                {NAV_LINKS.map((link) => (
                  <li key={link.id}>
                    <a href={link.href} className={linkClass}>
                      {header(link.id)}
                    </a>
                  </li>
                ))}
              </ul>
              <ul>
                <li>
                  <Link href="/login" className={linkClass}>
                    {header("login")}
                  </Link>
                </li>
                <li>
                  <Link href="/enrol" className={linkClass}>
                    {t("enrol")}
                  </Link>
                </li>
              </ul>
            </nav>
          </div>
          <p className="mt-10 border-t rule-dashed pt-5 text-sm text-ink-soft">{t("samples")}</p>
        </Frame>
      </div>
    </footer>
  );
}
