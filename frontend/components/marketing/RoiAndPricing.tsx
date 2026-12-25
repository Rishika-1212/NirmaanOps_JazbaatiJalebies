"use client";

import { useTranslations } from "next-intl";
import { useId, useState } from "react";
import { Crosshair, Frame } from "@/components/marketing/blueprint";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SlidingPillNav } from "@/components/ui/SlidingPillNav";
import { formatINR, formatQty } from "@/lib/i18n";
import { estimateRoi, PLAN_PRICE, SAMPLE_WAGE, withGst, type PlanId } from "@/lib/landing-math";

interface SliderProps {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  format: (value: number) => string;
  onChange: (value: number) => void;
}

function Slider({ label, value, min, max, step, format, onChange }: SliderProps) {
  const id = useId();
  return (
    <div>
      <div className="flex items-baseline justify-between gap-4">
        <label htmlFor={id} className="text-sm font-medium">
          {label}
        </label>
        <output htmlFor={id} className="num text-lg font-semibold">
          {format(value)}
        </output>
      </div>
      <input
        id={id}
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        aria-valuetext={format(value)}
        onChange={(event) => onChange(event.currentTarget.valueAsNumber)}
        className="mt-1 h-8 w-full accent-primary-coral"
      />
    </div>
  );
}

const PLANS: readonly PlanId[] = ["starter", "growth"];

export function RoiAndPricing() {
  const t = useTranslations("roi");
  const pricing = useTranslations("pricing");
  const closing = useTranslations("closing");
  const layoutId = useId();
  const [sites, setSites] = useState(3);
  const [workers, setWorkers] = useState(30);
  const [idleDays, setIdleDays] = useState(0.5);
  const [dailyWage, setDailyWage] = useState(SAMPLE_WAGE);
  const [plan, setPlan] = useState<PlanId>("growth");
  const result = estimateRoi({ sites, workers, idleDays, dailyWage, planPriceExGst: PLAN_PRICE[plan] });

  return (
    <section data-surface="light" className="cv-auto-[2110px] lg:cv-auto-[1250px] bg-surface">
      <Frame>
        <div className="grid border-t rule-dashed lg:grid-cols-2">
          <div className="px-4 py-14 sm:px-10">
            <h2 className="text-3xl font-bold leading-tight">{t("title")}</h2>
            <p className="mt-3 max-w-lg leading-relaxed text-ink-soft">{t("body")}</p>
            <div className="mt-8 grid gap-5">
              <Slider label={t("sites")} value={sites} min={1} max={20} step={1} format={formatQty} onChange={setSites} />
              <Slider label={t("workers")} value={workers} min={5} max={100} step={5} format={formatQty} onChange={setWorkers} />
              <Slider label={t("idle")} value={idleDays} min={0} max={5} step={0.5} format={formatQty} onChange={setIdleDays} />
              <Slider label={t("wage")} value={dailyWage} min={400} max={1500} step={50} format={formatINR} onChange={setDailyWage} />
            </div>
          </div>
          <div className="flex flex-col border-t rule-dashed p-2.5 lg:border-l lg:border-t-0">
            <Card className="flex flex-1 flex-col justify-center border-0 p-6 sm:p-8">
              <SlidingPillNav
                items={PLANS.map((id) => ({ id, label: pricing(id) }))}
                activeId={plan}
                onSelect={setPlan}
                label={t("plan")}
                layoutId={layoutId}
                tone="ink"
                className="self-start"
              />
              <dl className="mt-8 divide-y divide-line">
                <div className="flex items-baseline justify-between gap-4 py-3">
                  <dt className="text-ink-soft">{t("saved")}</dt>
                  <dd className="num font-semibold">{formatINR(result.saved)}</dd>
                </div>
                <div className="flex items-baseline justify-between gap-4 py-3">
                  <dt className="text-ink-soft">{t("cost")}</dt>
                  <dd className="num font-semibold">{formatINR(-result.cost)}</dd>
                </div>
              </dl>
              <div aria-live="polite" className="pt-10">
                <p className="font-medium">{t("net")}</p>
                <p className="num mt-1 text-4xl font-semibold tracking-tight sm:text-5xl">
                  {formatINR(result.net)}
                </p>
                <p className="mt-2 min-h-6 text-sm text-ink-soft">
                  {result.net < 0 && t("negative")}
                </p>
              </div>
            </Card>
          </div>
        </div>

        <div id="pricing" className="relative border-t rule-dashed px-4 py-14 sm:px-10">
          <h2 className="text-3xl font-bold leading-tight">{pricing("title")}</h2>
          <div className="mt-8 grid gap-2.5 md:grid-cols-2">
            {PLANS.map((id) => (
              <Card key={id} className="border-0 p-6 sm:p-8">
                <h3 className="text-xl font-bold">{pricing(id)}</h3>
                <p className="mt-4 flex flex-wrap items-baseline gap-x-2.5">
                  <span className="num text-4xl font-semibold tracking-tight">
                    {formatINR(PLAN_PRICE[id])}
                  </span>
                  <span className="text-ink-soft">{pricing("period")}</span>
                </p>
                <p className="mt-2 text-sm text-ink-soft">
                  {pricing("gst", { total: formatINR(withGst(PLAN_PRICE[id])) })}
                </p>
                <p className="mt-6 border-t border-line pt-5 leading-relaxed">
                  {pricing(`${id}Body`)}
                </p>
              </Card>
            ))}
          </div>
          <p className="mt-5 text-ink-soft">{pricing("monsoon")}</p>
          <Crosshair at="tl" />
          <Crosshair at="tr" />
        </div>

        <div className="relative flex flex-col items-start justify-between gap-6 border-y rule-dashed px-4 py-14 sm:flex-row sm:items-center sm:px-10">
          <p className="font-display text-3xl font-bold sm:text-4xl">{closing("title")}</p>
          <Button href="/onboarding" size="lg" corner>
            {closing("cta")}
          </Button>
          <Crosshair at="tl" />
          <Crosshair at="tr" />
        </div>
      </Frame>
    </section>
  );
}
