"use client";

import { ArrowUpRight } from "lucide-react";
import { useTranslations } from "next-intl";
import Image from "next/image";
import { Crosshair, Frame } from "@/components/marketing/blueprint";
import { Card } from "@/components/ui/Card";

const FEATURES = [
  { id: "voice", number: "01 /", image: "/media/card-voice.webp", href: "#voice" },
  { id: "material", number: "02 /", image: "/media/card-material.webp", href: "#simulator" },
  { id: "ripple", number: "03 /", image: "/media/card-ripple.webp", href: "#simulator" },
] as const;

export function BlueprintFeatureGrid() {
  const t = useTranslations("grid");
  return (
    <section id="platform" data-surface="light" className="cv-auto-[1700px] md:cv-auto-[930px] bg-surface">
      <Frame className="border-t">
        <h2 className="mx-auto max-w-4xl px-4 py-16 text-center text-[clamp(2rem,4.6vw,3.75rem)] font-extrabold uppercase leading-[1.05] tracking-[-0.02em] sm:py-20">
          {t("title")}
        </h2>
        <div className="relative grid border-y rule-dashed md:grid-cols-3">
          {FEATURES.map((feature) => (
            <div key={feature.id} className="border-b rule-dashed p-2.5 last:border-b-0 md:border-b-0 md:border-r md:last:border-r-0">
              <Card interactive className="group relative flex h-full flex-col border-0 p-5 sm:p-6">
                <div className="flex items-start justify-between gap-4">
                  <h3 className="text-xl font-bold">
                    <span className="num block text-sm font-medium text-ink-soft">
                      {feature.number}
                    </span>
                    {/* The link covers the whole card. */}
                    <a href={feature.href} className="after:absolute after:inset-0">
                      {t(`${feature.id}.title`)}
                    </a>
                  </h3>
                  <ArrowUpRight
                    aria-hidden="true"
                    size={26}
                    strokeWidth={1.75}
                    className="shrink-0 text-primary-coral"
                  />
                </div>
                <Image
                  src={feature.image}
                  alt={t(`${feature.id}.alt`)}
                  width={480}
                  height={480}
                  sizes="(min-width: 768px) 240px, 60vw"
                  className="mx-auto my-8 aspect-square w-3/5 object-cover"
                />
                <p className="leading-relaxed text-ink-soft">{t(`${feature.id}.body`)}</p>
              </Card>
            </div>
          ))}
          <Crosshair at="tl" />
          <Crosshair at="tr" />
          <Crosshair at="bl" />
          <Crosshair at="br" />
        </div>
        <p className="mx-auto max-w-xl text-balance px-4 py-14 text-center text-lg font-medium">{t("closing")}</p>
      </Frame>
    </section>
  );
}
