"use client";

import * as m from "framer-motion/m";
import { Check, CircleCheck, Mic, Plus, RotateCcw, Square, Volume2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState, type PointerEvent, type ReactNode } from "react";
import { Crosshair, Frame, PreviewChip } from "@/components/marketing/blueprint";
import { useVoicePreview } from "@/components/marketing/VoicePreview";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";
import { LOCALE_NAMES, useLocaleSwitch } from "@/lib/i18n";
import { orbBreathing } from "@/lib/motion";

const LEVELS = [14, 30, 52, 38, 70, 92, 60, 84, 44, 66, 34, 50, 22, 12];

function Phone({ label, children }: { label: string; children: ReactNode }) {
  const [rotation, setRotation] = useState({ x: 0, y: 0 });

  function followPointer(event: PointerEvent<HTMLElement>) {
    const bounds = event.currentTarget.getBoundingClientRect();
    const horizontal = (event.clientX - bounds.left) / bounds.width;
    const vertical = (event.clientY - bounds.top) / bounds.height;
    // Hovering at the top brings the phone's bottom forward; hovering at the
    // bottom brings its top forward, like tilting a physical phone in space.
    setRotation({ x: (0.5 - vertical) * 16, y: (horizontal - 0.5) * 10 });
  }

  return (
    <m.figure
      animate={{ rotateX: rotation.x, rotateY: rotation.y }}
      transition={{ type: "spring", stiffness: 280, damping: 24, mass: 0.7 }}
      style={{ perspective: 1200 }}
      className="group w-[17.5rem] shrink-0 snap-center [transform-style:preserve-3d] sm:w-72"
      onPointerMove={followPointer}
      onPointerLeave={() => setRotation({ x: 0, y: 0 })}
    >
      <figcaption className="eyebrow mb-4 text-center text-ink">{label}</figcaption>
      <div className="rounded-[2.6rem] border border-ink-muted bg-panel-charcoal p-2.5 shadow-[0_16px_0_rgb(17_18_20_/_0.14)]">
        <div
          data-surface="dark"
          className="relative flex h-[34rem] flex-col overflow-hidden rounded-[2.1rem] bg-surface px-4 pb-5 pt-4"
        >
          <div aria-hidden="true" className="mx-auto size-2.5 shrink-0 rounded-full bg-line" />
          {children}
        </div>
      </div>
    </m.figure>
  );
}

function LanguagePills() {
  return (
    <div aria-hidden="true" className="mx-auto mt-5 flex rounded-full border border-ink/20 p-0.5 text-xs">
      <span className="rounded-full bg-primary-coral px-3 py-1.5 font-semibold text-on-coral">
        {LOCALE_NAMES.mr}
      </span>
      <span className="px-3 py-1.5 text-ink-soft">{LOCALE_NAMES.hi}</span>
      <span className="px-3 py-1.5 text-ink-soft">{LOCALE_NAMES.en}</span>
    </div>
  );
}

function Orb({ small }: { small?: boolean }) {
  return (
    <div className={cn("relative mx-auto grid place-items-center", small ? "size-32" : "size-40")}>
      <m.span
        aria-hidden="true"
        animate={orbBreathing}
        className="absolute inset-0 rounded-full border border-primary-coral/50 bg-primary-coral/15"
      />
      <span
        className={cn(
          "relative grid place-items-center rounded-full bg-primary-coral text-on-coral",
          small ? "size-20" : "size-24",
        )}
      >
        <Mic aria-hidden="true" size={small ? 32 : 40} />
      </span>
    </div>
  );
}

function Level({ className }: { className: string }) {
  return (
    <div aria-hidden="true" className="flex h-12 items-center justify-center gap-1">
      {LEVELS.map((height, index) => (
        <span
          key={index}
          style={{ height: `${height}%` }}
          className={cn("w-1 rounded-full", className)}
        />
      ))}
    </div>
  );
}

/** Marathi first, with the reader's own language underneath when it differs. */
function Bilingual({
  native,
  local,
  className,
}: {
  native: string;
  local: string;
  className?: string;
}) {
  const { locale } = useLocaleSwitch();
  return (
    <span className={cn("block", className)}>
      <span lang="mr" className="block font-semibold text-ink">
        {native}
      </span>
      {locale !== "mr" && <span className="mt-0.5 block text-sm text-ink-soft">{local}</span>}
    </span>
  );
}

export function VoiceCompanionShowcase() {
  const t = useTranslations("voice");
  const screen = useTranslations("voice.screen");
  const native = useTranslations("voice.native");
  const hero = useTranslations("hero");
  const common = useTranslations("common");
  const preview = useVoicePreview();

  const actions = [
    { id: "confirm", icon: Check, className: "bg-safe-emerald/15 border-safe-emerald" },
    { id: "repeat", icon: RotateCcw, className: "border-ink/25" },
    { id: "addMore", icon: Plus, className: "border-ink/25" },
    { id: "done", icon: CircleCheck, className: "border-primary-coral" },
  ] as const;

  return (
    <section id="voice" data-surface="light" className="cv-auto-[1160px] bg-surface">
      <Frame className="border-t py-16 sm:py-24">
        <div className="mx-auto max-w-3xl px-4 text-center">
          <p className="eyebrow text-ink-soft">{t("eyebrow")}</p>
          <h2 className="mt-3 text-3xl font-bold leading-tight sm:text-5xl">{t("title")}</h2>
          <p className="mx-auto mt-4 max-w-2xl text-lg leading-relaxed text-ink-soft">{t("body")}</p>
          <div className="mt-7 flex flex-wrap items-center justify-center gap-4">
            <Button
              corner
              icon={<Mic aria-hidden="true" size={18} className="text-primary-coral" />}
              onClick={preview.open}
              onPointerEnter={preview.prepare}
              onFocus={preview.prepare}
            >
              {t("tryMic")}
            </Button>
            <PreviewChip>{common("preview")}</PreviewChip>
          </div>
        </div>

        <div
          role="region"
          aria-label={t("phones")}
          tabIndex={0}
          className="mt-14 flex snap-x snap-mandatory gap-6 overflow-x-auto px-[max(1rem,calc(50%-8.75rem))] pb-4 lg:justify-evenly lg:px-6"
        >
          <Phone label={t("step1")}>
            <LanguagePills />
            <div className="my-auto">
              <Orb />
              <Bilingual
                native={native("speak")}
                local={screen("tap")}
                className="mt-6 text-center text-2xl"
              />
            </div>
            <p className="text-center text-sm text-ink-soft">{screen("site")}</p>
          </Phone>

          <Phone label={t("step2")}>
            <div className="mt-5 border border-line bg-surface-raised p-4">
              <Bilingual native={native("heard")} local={screen("heard")} />
              <p className="mt-3 flex items-center gap-2 border-t border-line pt-3 text-sm text-ink-soft">
                <span aria-hidden="true" className="size-2 rounded-full bg-primary-coral" />
                <span className="num">0:04</span>
                {screen("speaking")}
              </p>
            </div>
            <div className="my-auto">
              <Orb small />
              <div className="mt-4">
                <Level className="bg-primary-coral" />
              </div>
            </div>
            <p className="flex min-h-12 items-center justify-center gap-2.5 border border-primary-coral text-sm font-semibold text-ink">
              <Square aria-hidden="true" size={14} className="fill-primary-coral text-primary-coral" />
              {screen("stop")}
            </p>
          </Phone>

          <Phone label={t("step3")}>
            <p className="mx-auto mt-5 flex items-center gap-2 rounded-full border border-safe-emerald px-3 py-1 text-sm text-ink">
              <Volume2 aria-hidden="true" size={15} className="text-safe-emerald" />
              <span lang="mr">{native("replying")}</span>
            </p>
            <div className="mt-3">
              <Level className="bg-safe-emerald" />
            </div>
            <div className="mt-3 border border-line bg-surface-raised p-3.5">
              <p className="text-sm text-ink-soft">{screen("stock")}</p>
              <div className="mt-1 flex flex-wrap items-center justify-between gap-2">
                <p className="text-xl font-semibold text-ink">
                  <span className="num">26 / 30</span> {screen("bags")}
                </p>
                <Badge tone="warn">{hero("short")}</Badge>
              </div>
              <p className="mt-1.5 text-sm text-ink-soft">{screen("status")}</p>
            </div>
            <Bilingual
              native={native("next")}
              local={screen("next")}
              className="mt-auto text-center text-lg"
            />
            <div className="mt-3 grid grid-cols-2 gap-2">
              {actions.map(({ id, icon: Icon, className }) => (
                <div key={id} className={cn("flex items-center gap-2 border px-2.5 py-2", className)}>
                  <Icon aria-hidden="true" size={17} className="shrink-0 text-ink" />
                  <Bilingual native={native(id)} local={screen(id)} className="leading-tight" />
                </div>
              ))}
            </div>
          </Phone>
        </div>
        <Crosshair at="tl" />
        <Crosshair at="tr" />
      </Frame>
    </section>
  );
}
