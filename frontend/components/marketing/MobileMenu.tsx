"use client";

import { useTranslations } from "next-intl";
import { useRef } from "react";
import { DEMO_URL, NAV_LINKS } from "@/components/marketing/nav-links";
import { Button } from "@/components/ui/Button";
import { Drawer } from "@/components/ui/Drawer";
import { LanguageSwitcher } from "@/components/ui/LanguageSwitcher";

export default function MobileMenu({ open, onClose }: { open: boolean; onClose: () => void }) {
  const t = useTranslations("header");
  const common = useTranslations("common");
  const target = useRef<string | null>(null);

  // Scrolling waits for the drawer to go; focus returning would cancel it.
  const scrollToTarget = () => {
    if (!target.current) return;
    document.querySelector(target.current)?.scrollIntoView();
    window.history.pushState(null, "", target.current);
    target.current = null;
  };

  return (
    <Drawer open={open} onClose={onClose} onClosed={scrollToTarget} title={common("menu")}>
      <nav aria-label={t("nav")} className="flex flex-col">
        {NAV_LINKS.map((link) => (
          <a
            key={link.id}
            href={link.href}
            onClick={(event) => {
              event.preventDefault();
              target.current = link.href;
              onClose();
            }}
            className="flex min-h-13 items-center border-b rule-dashed text-lg font-semibold text-ink"
          >
            {t(link.id)}
          </a>
        ))}
      </nav>
      <p className="mt-8 text-sm text-ink-soft">{common("language")}</p>
      <LanguageSwitcher className="mt-2" />
      <div className="mt-8 grid gap-3">
        <Button href={DEMO_URL ?? "/onboarding"} size="lg" corner>
          {DEMO_URL ? t("demo") : t("start")}
        </Button>
        <Button href="/login" size="lg" variant="outline">
          {t("login")}
        </Button>
      </div>
    </Drawer>
  );
}
