"use client";

import { Menu } from "lucide-react";
import { useTranslations } from "next-intl";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { DEMO_URL, NAV_LINKS } from "@/components/marketing/nav-links";
import { Button } from "@/components/ui/Button";
import { LanguageSwitcher } from "@/components/ui/LanguageSwitcher";
import { LogoMark } from "@/components/ui/LogoMark";
import { cn } from "@/lib/cn";

const MobileMenu = dynamic(() => import("@/components/marketing/MobileMenu"), { ssr: false });

/**
 * True while an element marked `data-band="dark"` sits under the header's
 * midline. The observer watches a one-pixel strip, so no scroll handler runs.
 */
function useOverDarkBand(): [boolean, React.RefObject<HTMLElement | null>] {
  const header = useRef<HTMLElement>(null);
  const [dark, setDark] = useState(false);

  useEffect(() => {
    const bands = document.querySelectorAll('[data-band="dark"]');
    let observer: IntersectionObserver | null = null;
    let viewport = 0;

    const observe = () => {
      if (window.innerHeight === viewport) return;
      viewport = window.innerHeight;
      const line = Math.round((header.current?.offsetHeight ?? 72) / 2);
      const under = new Set<Element>();
      observer?.disconnect();
      observer = new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            if (entry.isIntersecting) under.add(entry.target);
            else under.delete(entry.target);
          }
          setDark(under.size > 0);
        },
        { rootMargin: `-${line}px 0px -${Math.max(viewport - line - 1, 0)}px 0px` },
      );
      bands.forEach((band) => observer?.observe(band));
    };

    observe();
    window.addEventListener("resize", observe);
    return () => {
      window.removeEventListener("resize", observe);
      observer?.disconnect();
    };
  }, []);

  return [dark, header];
}

export function SiteHeader() {
  const t = useTranslations("header");
  const common = useTranslations("common");
  const [dark, header] = useOverDarkBand();
  const [menu, setMenu] = useState<"idle" | "open" | "closed">("idle");

  return (
    <>
      <header
        ref={header}
        data-surface={dark ? "dark" : "light"}
        className="sticky top-0 z-40 h-[72px] border-b rule-dashed"
      >
        {/* Two stacked fills crossfade, so only opacity animates. */}
        <span aria-hidden="true" className="absolute inset-0 bg-shell-light" />
        <span
          aria-hidden="true"
          className={cn(
            "absolute inset-0 bg-panel-obsidian transition-opacity duration-200 ease-page",
            dark ? "opacity-100" : "opacity-0",
          )}
        />
        <div className="relative mx-auto flex h-full max-w-[1408px] items-center justify-between gap-4 px-5 sm:px-8">
          <Link href="/" className="flex items-center gap-2.5 text-ink">
            <LogoMark />
            <span className="font-display text-lg font-bold">{common("brand")}</span>
          </Link>

          <nav aria-label={t("nav")} className="hidden items-center lg:flex">
            {NAV_LINKS.map((link, index) => (
              <a
                key={link.id}
                href={link.href}
                className={cn(
                  "eyebrow px-4 py-2 text-ink hover:underline hover:underline-offset-4",
                  index > 0 && "border-l rule-dashed",
                )}
              >
                {t(link.id)}
              </a>
            ))}
          </nav>

          <div className="flex items-center gap-3">
            <LanguageSwitcher className="max-xl:hidden" />
            <Button
              href="/login"
              variant="outline"
              size="sm"
              className="rounded-full max-sm:hidden"
            >
              {t("login")}
            </Button>
            <Button
              href={DEMO_URL ?? "/onboarding"}
              size="sm"
              corner
              className="whitespace-nowrap max-sm:hidden"
            >
              {DEMO_URL ? t("demo") : t("start")}
            </Button>
            <button
              type="button"
              aria-label={common("menu")}
              aria-haspopup="dialog"
              onClick={() => setMenu("open")}
              className="grid size-11 place-items-center text-ink xl:hidden"
            >
              <Menu aria-hidden="true" size={22} />
            </button>
          </div>
        </div>
      </header>
      {menu !== "idle" && <MobileMenu open={menu === "open"} onClose={() => setMenu("closed")} />}
    </>
  );
}
