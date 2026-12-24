"use client";

import { Mic } from "lucide-react";
import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { Crosshair, Frame, PreviewChip } from "@/components/marketing/blueprint";
import { SiteFilm } from "@/components/marketing/SiteFilm";
import { useVoicePreview } from "@/components/marketing/VoicePreview";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Popover } from "@/components/ui/Popover";
import { cn } from "@/lib/cn";
import { formatINR, formatLakh } from "@/lib/i18n";
import { FRIDAY_BUFFER } from "@/lib/landing-math";

interface ProofProps {
  dot: string;
  label: string;
  value: string;
  note?: ReactNode;
}

function Proof({ dot, label, value, note }: ProofProps) {
  return (
    <div className="glass-slate h-full border border-line p-2.5 text-ink sm:p-3.5">
      <p className="flex items-center gap-2 text-xs font-medium">
        <span aria-hidden="true" className={cn("size-1.5 shrink-0 rounded-full", dot)} />
        {label}
      </p>
      <p className="num mt-1.5 whitespace-nowrap text-lg font-semibold sm:text-2xl">{value}</p>
      {note}
    </div>
  );
}

export function BlueprintHero() {
  const t = useTranslations("hero");
  const common = useTranslations("common");
  const preview = useVoicePreview();

  return (
    <section data-surface="light" className="bg-surface">
      <Frame>
        <div className="grid lg:min-h-[min(720px,calc(100svh-72px))] lg:grid-cols-2">
          <div className="flex flex-col justify-center px-4 py-12 sm:px-10 lg:py-16">
            <p className="eyebrow text-ink-soft">{t("eyebrow")}</p>
            <h1 className="mt-5 text-[clamp(2.25rem,5vw,4.25rem)] font-extrabold uppercase leading-[1.02] tracking-[-0.025em]">
              {t("title")}
            </h1>
            <p className="mt-6 max-w-[34rem] text-lg leading-relaxed text-ink-soft">{t("body")}</p>
            <div className="mt-9 flex flex-wrap gap-3.5">
              <Button
                size="lg"
                corner
                icon={<Mic aria-hidden="true" size={18} className="text-primary-coral" />}
                onClick={preview.open}
                onPointerEnter={preview.prepare}
                onFocus={preview.prepare}
              >
                {t("tryVoice")}
              </Button>
              <Button href="/onboarding?import=1" size="lg" variant="dashed">
                {t("importSheet")}
              </Button>
            </div>
          </div>

          <div className="relative border-t rule-dashed p-1.5 lg:border-l lg:border-t-0">
            <div className="relative aspect-[6/5] size-full overflow-hidden bg-card-slate-glass sm:aspect-[3/2] lg:aspect-auto">
              <SiteFilm />
            </div>
            <div data-surface="slate" className="absolute inset-x-4 bottom-4 sm:inset-x-6 sm:bottom-6">
              <div className="glass-slate mb-2 w-fit">
                <PreviewChip>{common("preview")}</PreviewChip>
              </div>
              <div className="grid grid-cols-3 gap-2">
                <Proof dot="bg-safe-emerald" label={t("crew")} value="92%" />
                <Proof
                  dot="bg-warn-amber"
                  label={t("cement")}
                  value="26 / 30"
                  note={
                    <Badge tone="warn" className="mt-1.5 border-ink/50">
                      {t("short")}
                    </Badge>
                  }
                />
                <Popover
                  align="right"
                  className="h-full [&>button]:h-full"
                  trigger={
                    <Proof
                      dot="bg-safe-emerald"
                      label={t("buffer")}
                      value={formatLakh(FRIDAY_BUFFER)}
                    />
                  }
                >
                  {t("bufferExact", { amount: formatINR(FRIDAY_BUFFER) })}
                </Popover>
              </div>
            </div>
          </div>
        </div>
        <Crosshair at="tl" />
        <Crosshair at="tr" />
        <Crosshair at="bl" />
        <Crosshair at="br" />
      </Frame>
    </section>
  );
}
