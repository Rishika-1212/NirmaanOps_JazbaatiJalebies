"use client";

import * as m from "framer-motion/m";
import { Mic, Square } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useId, useRef, useState } from "react";
import { PreviewChip } from "@/components/marketing/blueprint";
import { Drawer } from "@/components/ui/Drawer";
import { SlidingPillNav } from "@/components/ui/SlidingPillNav";
import { Toggle } from "@/components/ui/Toggle";
import { formatQty, LOCALE_NAMES, useLocaleSwitch } from "@/lib/i18n";
import { orbBreathing } from "@/lib/motion";
import {
  createRecognition,
  parseSiteUpdate,
  speak,
  SPEECH_TAG,
  stopSpeaking,
  type PreviewEntry,
  type Recognition,
  type SpokenLang,
} from "@/lib/voice-preview";

const SPOKEN: readonly SpokenLang[] = ["mr", "hi", "en"];
const languageItems = SPOKEN.map((lang) => ({ id: lang, label: LOCALE_NAMES[lang], lang }));

type MicState = "ready" | "listening" | "unsupported" | "denied" | "nothing";

interface VoicePreviewDrawerProps {
  open: boolean;
  onClose: () => void;
}

export default function VoicePreviewDrawer({ open, onClose }: VoicePreviewDrawerProps) {
  const t = useTranslations("preview");
  return (
    <Drawer open={open} onClose={onClose} title={t("title")} description={t("body")}>
      <PreviewBody />
    </Drawer>
  );
}

function PreviewBody() {
  const t = useTranslations("preview");
  const chip = useTranslations("common");
  const { locale } = useLocaleSwitch();
  const layoutId = useId();
  const [lang, setLang] = useState<SpokenLang>(locale === "hi-Latn" ? "hi" : locale);
  const [mic, setMic] = useState<MicState>("ready");
  const [heard, setHeard] = useState<{ text: string; lang: SpokenLang } | null>(null);
  const [readAloud, setReadAloud] = useState(true);
  const recognition = useRef<Recognition | null>(null);

  useEffect(
    () => () => {
      recognition.current?.abort();
      recognition.current = null;
      stopSpeaking();
    },
    [],
  );

  const describe = (entry: PreviewEntry) =>
    entry.kind === "workers" ? t("workers") : t(`bags.${entry.movement}`);

  const accept = (text: string, spoken: SpokenLang) => {
    setHeard({ text, lang: spoken });
    if (!readAloud) return;
    const reply = parseSiteUpdate(text)
      .map((entry) => `${describe(entry)}: ${entry.count}`)
      .join(". ");
    // The reply is worded in the page language, so it needs that voice.
    speak(reply || t("noMatch"), locale === "mr" ? "mr-IN" : locale === "en" ? "en-IN" : "hi-IN");
  };

  const cancel = () => {
    const current = recognition.current;
    recognition.current = null;
    current?.abort();
  };

  const listen = () => {
    if (mic === "listening") {
      recognition.current?.stop();
      return;
    }
    const next = createRecognition();
    if (!next) {
      setMic("unsupported");
      return;
    }
    stopSpeaking();
    recognition.current = next;
    let transcript = "";
    let failure: MicState | null = null;
    next.lang = SPEECH_TAG[lang];
    next.interimResults = true;
    next.continuous = false;
    next.onresult = (event) => {
      if (recognition.current !== next) return;
      transcript = Array.from(event.results, (result) => result[0]?.transcript ?? "").join(" ");
      setHeard({ text: transcript, lang });
    };
    next.onerror = (event) => {
      failure = event.error === "not-allowed" ? "denied" : event.error === "no-speech" ? "nothing" : "unsupported";
    };
    next.onend = () => {
      if (recognition.current !== next) return;
      recognition.current = null;
      if (transcript.trim()) {
        setMic("ready");
        accept(transcript.trim(), lang);
      } else {
        setMic(failure ?? "nothing");
      }
    };
    setHeard(null);
    setMic("listening");
    try {
      next.start();
    } catch {
      recognition.current = null;
      setMic("unsupported");
    }
  };

  const listening = mic === "listening";
  const entries = heard ? parseSiteUpdate(heard.text) : [];

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <PreviewChip>{chip("preview")}</PreviewChip>
        <SlidingPillNav
          items={languageItems}
          activeId={lang}
          onSelect={(next) => {
            cancel();
            setMic("ready");
            setLang(next);
          }}
          label={chip("language")}
          layoutId={layoutId}
          tone="ink"
          size="sm"
        />
      </div>

      <div className="flex flex-col items-center gap-4 border rule-dashed px-4 py-8 text-center">
        <div className="relative grid size-28 place-items-center">
          {listening && (
            <m.span
              aria-hidden="true"
              animate={orbBreathing}
              className="absolute inset-0 rounded-full bg-primary-coral/30"
            />
          )}
          <button
            type="button"
            onClick={listen}
            aria-label={listening ? t("stop") : t("start")}
            className="relative grid size-20 place-items-center rounded-full bg-primary-coral text-on-coral transition-transform duration-150 ease-page active:scale-95"
          >
            {listening ? (
              <Square aria-hidden="true" size={26} fill="currentColor" />
            ) : (
              <Mic aria-hidden="true" size={32} />
            )}
          </button>
        </div>
        <p role="status" className="max-w-xs text-sm font-medium text-ink">
          {t(mic)}
        </p>
        <p className="max-w-xs text-sm text-ink-soft">{t("privacy")}</p>
      </div>

      <div>
        <p className="text-sm font-medium text-ink">{t("samples")}</p>
        <div className="mt-2 grid gap-2">
          {(["a", "b"] as const).map((sample) => (
            <button
              key={sample}
              type="button"
              lang={lang}
              onClick={() => {
                cancel();
                setMic("ready");
                accept(t(`sample.${lang}.${sample}`), lang);
              }}
              className="min-h-11 border border-line px-3.5 py-2 text-left text-sm text-ink hover:bg-ink/5"
            >
              {t(`sample.${lang}.${sample}`)}
            </button>
          ))}
        </div>
      </div>

      {heard && (
        <div aria-live="polite" className="border-t rule-dashed pt-5">
          <p className="text-sm text-ink-soft">{t("heard")}</p>
          <p lang={heard.lang} className="mt-1 text-lg font-semibold text-ink">
            {heard.text}
          </p>
          {!listening && (
            <>
              <p className="mt-4 text-sm text-ink-soft">{t("draft")}</p>
              {entries.length > 0 ? (
                <dl className="mt-1 divide-y divide-line">
                  {entries.map((entry, index) => (
                    <div
                      key={`${entry.kind}-${index}`}
                      className="flex items-baseline justify-between gap-4 py-2"
                    >
                      <dt className="text-sm text-ink">{describe(entry)}</dt>
                      <dd className="num text-lg font-semibold text-ink">
                        {formatQty(entry.count)}
                      </dd>
                    </div>
                  ))}
                </dl>
              ) : (
                <p className="mt-1 text-sm text-ink">{t("noMatch")}</p>
              )}
            </>
          )}
        </div>
      )}

      <Toggle
        checked={readAloud}
        onChange={(next) => {
          if (!next) stopSpeaking();
          setReadAloud(next);
        }}
        label={t("readAloud")}
      />
    </div>
  );
}
