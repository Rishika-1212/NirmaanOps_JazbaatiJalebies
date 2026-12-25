"use client";

import { Check, Mic, TriangleAlert, Undo2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { useId, useState, type ReactNode } from "react";
import { Crosshair, PreviewChip } from "@/components/marketing/blueprint";
import { Badge } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { SlidingPillNav } from "@/components/ui/SlidingPillNav";
import { cn } from "@/lib/cn";
import { formatINR, LOCALE_NAMES } from "@/lib/i18n";
import {
  brassGap,
  brassVolume,
  cashSwing,
  SHOCK_IDS,
  SHOCKS,
  type BrassUnit,
  type ShockId,
} from "@/lib/landing-math";

type Spoken = "mr" | "hi" | "en";

const SPOKEN: ReadonlyArray<{ id: Spoken; label: string; lang: Spoken }> = [
  { id: "mr", label: LOCALE_NAMES.mr, lang: "mr" },
  { id: "hi", label: LOCALE_NAMES.hi, lang: "hi" },
  { id: "en", label: LOCALE_NAMES.en, lang: "en" },
];

/** Percent heights of a fixed sample waveform per language. */
const WAVES: Record<Spoken, readonly number[]> = {
  mr: [8, 14, 26, 44, 30, 58, 92, 70, 40, 88, 62, 34, 20, 46, 78, 100, 66, 42, 24, 52, 84, 72, 48, 60, 36, 18, 40, 68, 50, 28, 14, 8],
  hi: [8, 20, 48, 76, 54, 32, 18, 40, 72, 96, 80, 52, 30, 22, 50, 64, 90, 74, 38, 26, 44, 82, 58, 34, 70, 88, 46, 24, 36, 20, 12, 8],
  en: [8, 12, 34, 62, 86, 50, 28, 16, 38, 66, 44, 74, 98, 60, 36, 22, 14, 30, 56, 80, 64, 90, 42, 26, 48, 70, 32, 52, 24, 16, 10, 8],
};

function ProofCard({ title, body, children }: { title: string; body: string; children: ReactNode }) {
  return (
    <Card
      interactive
      className="group flex flex-col border-ink/25 p-5 transition-[border-color,box-shadow] duration-300 hover:border-primary-coral hover:shadow-[0_14px_0_rgb(242_78_91_/_0.16)] sm:p-6"
    >
      <h3 className="font-mono text-base font-semibold">{title}</h3>
      <p className="mt-1 text-sm text-ink-soft">{body}</p>
      <div className="mt-6 flex flex-1 flex-col">{children}</div>
    </Card>
  );
}

function VoiceCard() {
  const t = useTranslations("terra.voice");
  const layoutId = useId();
  const [lang, setLang] = useState<Spoken>("mr");
  const [confirmed, setConfirmed] = useState(false);

  return (
    <ProofCard title={t("title")} body={t("body")}>
      <SlidingPillNav
        items={SPOKEN}
        activeId={lang}
        onSelect={setLang}
        label={t("language")}
        layoutId={layoutId}
        tone="ink"
        size="sm"
        className="self-start"
      />
      <div aria-hidden="true" className="mt-5 flex h-20 items-center gap-[3px]">
        {WAVES[lang].map((height, index) => (
          <span
            key={index}
            style={{ transform: `scaleY(${height / 100})` }}
            className="h-full flex-1 rounded-full bg-primary-coral transition-transform duration-300 ease-page"
          />
        ))}
      </div>
      <p lang={lang} className="mt-5 flex items-start gap-2 text-ink">
        <Mic aria-hidden="true" size={16} className="mt-1 shrink-0 text-ink-soft" />
        {t(`samples.${lang}`)}
      </p>
      <p className="num mt-3 text-xl font-semibold text-ink">{t("result", { used: 29, left: 26 })}</p>
      <div className="mt-auto flex min-h-10 flex-wrap items-center justify-between gap-3 pt-6">
        <span role="status">
          <Badge tone={confirmed ? "safe" : "warn"}>{confirmed ? t("confirmed") : t("draft")}</Badge>
        </span>
        <button
          type="button"
          onClick={() => setConfirmed((current) => !current)}
          className="inline-flex min-h-10 items-center gap-2 border border-ink/35 px-3.5 text-sm font-semibold text-ink hover:bg-ink/5"
        >
          {confirmed ? <Undo2 aria-hidden="true" size={16} /> : <Check aria-hidden="true" size={16} />}
          {confirmed ? t("undo") : t("confirm")}
        </button>
      </div>
    </ProofCard>
  );
}

function Money({ label, amount, strong }: { label: string; amount: number; strong?: boolean }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2.5">
      <dt className={cn("text-sm", strong ? "font-semibold text-ink" : "text-ink-soft")}>{label}</dt>
      <dd
        className={cn(
          "num whitespace-nowrap font-semibold",
          amount < 0 ? "text-danger-crimson" : "text-safe-emerald",
        )}
      >
        {formatINR(amount, { signed: true })}
      </dd>
    </div>
  );
}

function RippleCard() {
  const t = useTranslations("terra.ripple");
  const [active, setActive] = useState<ShockId>("ra");
  const shock = SHOCKS[active];

  return (
    <ProofCard title={t("title")} body={t("body")}>
      <div role="group" aria-label={t("group")} className="flex flex-wrap gap-2">
        {SHOCK_IDS.map((id) => (
          <button
            key={id}
            type="button"
            aria-pressed={id === active}
            onClick={() => setActive(id)}
            className={cn(
              "min-h-11 border px-3.5 text-sm font-semibold transition-colors duration-150",
              id === active
                ? "border-primary-coral bg-primary-coral text-on-coral"
                : "border-ink/30 text-ink hover:bg-ink/5",
            )}
          >
            {t(`shocks.${id}`)}
          </button>
        ))}
      </div>
      <div aria-live="polite" className="mt-4 flex flex-1 flex-col">
        <dl className="divide-y divide-line">
          <Money label={t("optionA")} amount={shock.optionA} />
          <Money label={t("optionB")} amount={shock.optionB} />
          <Money strong label={t("pnl")} amount={shock.pnl} />
          <Money strong label={t("swing")} amount={cashSwing(shock)} />
        </dl>
        <p className="mt-auto pt-4 text-sm leading-relaxed text-ink-soft">{t(`why.${active}`)}</p>
      </div>
    </ProofCard>
  );
}

const PLASTER_MM = 12;
const WALL_MM = 230;

function BrassCard() {
  const t = useTranslations("terra.brass");
  const layoutId = useId();
  const sliderId = useId();
  const [unit, setUnit] = useState<BrassUnit>("area");
  const [thickness, setThickness] = useState(PLASTER_MM);

  return (
    <ProofCard title={t("title")} body={t("body")}>
      <SlidingPillNav
        items={[
          { id: "area", label: t("area") },
          { id: "volume", label: t("volume") },
        ]}
        activeId={unit}
        onSelect={setUnit}
        label={t("group")}
        layoutId={layoutId}
        tone="ink"
        size="sm"
        className="max-w-full self-start"
      />
      <div className="mt-6 flex items-baseline justify-between gap-4">
        <label htmlFor={sliderId} className="text-sm text-ink-soft">
          {t("thickness")}
        </label>
        <output htmlFor={sliderId} className="num font-semibold text-ink">
          {thickness} mm
        </output>
      </div>
      <input
        id={sliderId}
        type="range"
        min={PLASTER_MM}
        max={WALL_MM}
        value={thickness}
        aria-valuetext={`${thickness} mm`}
        onChange={(event) => setThickness(event.currentTarget.valueAsNumber)}
        className="mt-2 h-8 w-full accent-primary-coral"
      />
      <p className="num flex justify-between text-xs text-ink-soft" aria-hidden="true">
        <span>{PLASTER_MM} mm</span>
        <span>{WALL_MM} mm</span>
      </p>
      <p className="mt-5 flex items-baseline justify-between gap-4 border-t border-line pt-4">
        <span className="text-sm text-ink-soft">{t("one")}</span>
        <span className="num font-semibold text-ink">
          {brassVolume(unit, thickness).toFixed(3)} m³
        </span>
      </p>
      <div className="mt-auto pt-6">
        <div className="flex gap-3 border border-warn-amber/70 bg-warn-amber/10 p-3.5">
          <TriangleAlert aria-hidden="true" size={18} className="mt-0.5 shrink-0 text-warn-amber" />
          <div>
            <p className="font-semibold tabular-nums text-ink">
              {t("gap", { ratio: brassGap(thickness) })}
            </p>
            <p className="mt-0.5 text-sm text-ink-soft">
              {thickness === PLASTER_MM ? t("plaster") : t("other")}
            </p>
          </div>
        </div>
      </div>
    </ProofCard>
  );
}

/** Two small wireframes built from the same tokens, one per polarity. */
function Miniature({ surface }: { surface: "light" | "dark" }) {
  return (
    <div
      aria-hidden="true"
      data-surface={surface}
      className="aspect-[16/10] w-full max-w-72 border border-line bg-surface p-3"
    >
      <div className="flex items-center justify-between">
        <span className="h-1.5 w-10 bg-ink" />
        <span className="h-2.5 w-7 bg-primary-coral" />
      </div>
      {surface === "light" ? (
        <div className="mt-5 grid grid-cols-2 gap-3">
          <div className="space-y-1.5">
            <span className="block h-2.5 bg-ink" />
            <span className="block h-2.5 w-4/5 bg-ink" />
            <span className="block h-1 w-full bg-ink-soft/50" />
            <span className="block h-1 w-2/3 bg-ink-soft/50" />
            <span className="mt-2 block h-3.5 w-12 bg-ink" />
          </div>
          <span className="block h-20 bg-card-slate-glass" />
        </div>
      ) : (
        <div className="mt-4 grid grid-cols-3 gap-1.5">
          {["bg-safe-emerald", "bg-warn-amber", "bg-danger-crimson"].map((dot) => (
            <span key={dot} className="flex h-9 flex-col justify-between bg-surface-raised p-1.5">
              <span className={cn("size-1.5 rounded-full", dot)} />
              <span className="h-1.5 w-8 bg-ink" />
            </span>
          ))}
          <span className="col-span-3 flex h-16 items-end gap-1 bg-surface-raised p-1.5">
            {[50, 80, 45, 60, 38, 72, 55, 90, 40, 65].map((height, index) => (
              <span
                key={index}
                style={{ height: `${height}%` }}
                className={cn("flex-1", index === 5 ? "bg-primary-coral" : "bg-ink-soft/50")}
              />
            ))}
          </span>
        </div>
      )}
    </div>
  );
}

function ParityStrip() {
  const t = useTranslations("terra.parity");
  return (
    <div data-surface="light" className="bg-surface px-5 py-14 sm:px-8">
      <div className="mx-auto max-w-[1176px]">
        <h3 className="text-2xl font-bold">{t("title")}</h3>
        <div className="mt-8 grid items-center gap-6 md:grid-cols-[1fr_auto_1fr]">
          <figure>
            <Miniature surface="light" />
            <figcaption className="mt-3 text-sm text-ink-soft">{t("light")}</figcaption>
          </figure>
          <p className="flex items-center gap-2 text-sm font-medium">
            <span aria-hidden="true" className="flex -space-x-1.5">
              <span className="size-4 rounded-full bg-primary-coral" />
              <span className="size-4 rounded-full bg-panel-obsidian" />
            </span>
            {t("tokens")}
          </p>
          <figure className="w-full max-w-72 md:justify-self-end">
            <Miniature surface="dark" />
            <figcaption className="mt-3 text-sm text-ink-soft">{t("dark")}</figcaption>
          </figure>
        </div>
      </div>
    </div>
  );
}

export function TerraProofBand() {
  const t = useTranslations("terra");
  const common = useTranslations("common");
  return (
    <section id="simulator" className="cv-auto-[2440px] lg:cv-auto-[1225px]">
      <div data-band="dark" data-surface="dark" className="relative bg-surface">
        <div aria-hidden="true" className="absolute inset-0 bg-crosshair-grid opacity-60" />
        <div className="relative px-5 py-16 sm:px-8 sm:py-24">
          <div className="mx-auto max-w-[1176px]">
            <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
              <p className="eyebrow text-ink-soft">{t("eyebrow")}</p>
              <PreviewChip>{common("preview")}</PreviewChip>
            </div>
            <h2 className="mt-4 max-w-2xl text-3xl font-bold leading-tight sm:text-4xl">
              {t("title")}
            </h2>
            <div className="relative mt-10">
              <div className="grid gap-5 lg:grid-cols-3">
                <VoiceCard />
                <RippleCard />
                <BrassCard />
              </div>
              <Crosshair at="tl" />
              <Crosshair at="tr" />
              <Crosshair at="bl" />
              <Crosshair at="br" />
            </div>
          </div>
        </div>
      </div>
      <ParityStrip />
    </section>
  );
}
