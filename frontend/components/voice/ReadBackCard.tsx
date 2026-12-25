'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { playReadBack, stopPlayback } from '@/lib/audio/prompts';
import type { Locale } from '@/lib/api/types';
import { fieldNumber, fieldText } from '@/lib/field/strings';
import { CheckIcon, CrossIcon, MaterialIcon, PinIcon, RepeatIcon, SpeakerIcon, VendorIcon } from './icons';

export interface ReadBackItem {
  icon: string;
  title: string;
  quantity: number | null;
  unitLabel: string | null;
  packQuantity: number | null;
  packUnit: string | null;
  vendorLabel: string | null;
  siteLabel: string | null;
  text: string;
  audioUrl: string | null;
}

export interface ReadBackCardProps {
  item: ReadBackItem;
  locale: Locale;
  voiceSpeed: number;
  /** When false the person starts the read-back with the Listen button. */
  autoSpeak: boolean;
  /** An answer is on its way to the server or the phone's storage. */
  busy: boolean;
  message: string | null;
  onYes: (readbackDoneAt: number) => void;
  onNo: (readbackDoneAt: number) => void;
}

/**
 * Give this a `key` that changes with the content: a new version must be heard
 * again. Yes and No stay disabled until `readback_done_at` exists, which only a
 * read-back that ran to its end produces.
 */
export function ReadBackCard({
  item, locale, voiceSpeed, autoSpeak, busy, message, onYes, onNo,
}: ReadBackCardProps) {
  const [readbackDoneAt, setReadbackDoneAt] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const run = useRef(0);
  const { text, audioUrl } = item;

  const speak = useCallback(async () => {
    const id = ++run.current;
    setPlaying(true);
    const outcome = await playReadBack({ text, audioUrl }, locale, { rate: voiceSpeed });
    if (id !== run.current) return;
    setPlaying(false);
    if (outcome.completedAt !== null) setReadbackDoneAt((earlier) => earlier ?? outcome.completedAt);
  }, [text, audioUrl, locale, voiceSpeed]);

  useEffect(() => {
    if (autoSpeak) void speak();
    return () => {
      run.current += 1;
      stopPlayback();
    };
    // Read once per card; `speak` changing with the speed must not restart it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const ready = readbackDoneAt !== null && !busy;
  const answer = (send: (at: number) => void) => () => {
    if (readbackDoneAt === null || busy) return;
    stopPlayback();
    send(readbackDoneAt);
  };

  return (
    <section aria-live="polite" className="w-full rounded-[28px] border border-white/10 bg-obsidian-2 p-5 text-white">
      <div className="flex items-center gap-4">
        <span className="grid size-20 shrink-0 place-items-center rounded-3xl bg-white/8 text-5xl text-white">
          <MaterialIcon name={item.icon} />
        </span>
        <h2 className="min-w-0 text-2xl font-semibold leading-tight">{item.title}</h2>
      </div>

      <p className="mt-4 flex flex-wrap items-baseline gap-x-3">
        <span className={`num font-semibold leading-none ${item.quantity === null ? 'text-3xl' : 'text-7xl'}`} data-testid="readback-quantity">
          {item.quantity === null ? fieldText('notAvailable', locale) : fieldNumber(item.quantity, locale)}
        </span>
        {item.unitLabel && <span className="text-3xl text-white/85">{item.unitLabel}</span>}
        {item.packQuantity !== null && item.packUnit && (
          <span className="num rounded-full bg-white/10 px-3 py-1 text-xl">
            {fieldNumber(item.packQuantity, locale)} {item.packUnit}
          </span>
        )}
      </p>

      <div className="mt-4 flex flex-wrap gap-2 text-lg text-white/85">
        {item.vendorLabel && (
          <span className="inline-flex items-center gap-2 rounded-full bg-white/8 px-3 py-1.5"><VendorIcon className="text-2xl" />{item.vendorLabel}</span>
        )}
        {item.siteLabel && (
          <span className="inline-flex items-center gap-2 rounded-full bg-white/8 px-3 py-1.5"><PinIcon className="text-2xl" />{item.siteLabel}</span>
        )}
      </div>

      <p className="mt-4 text-xl leading-relaxed">{text}</p>
      <p role="status" className="min-h-8 pt-1 text-lg text-amber">{message}</p>

      <div className="mt-2 grid grid-cols-2 gap-3">
        <button
          type="button" disabled={!ready} onClick={answer(onYes)}
          className="grid min-h-28 place-items-center gap-1 rounded-3xl bg-emerald py-3 text-2xl font-semibold text-obsidian transition-opacity disabled:opacity-30"
        >
          <CheckIcon className="text-5xl" />{fieldText('yes', locale)}
        </button>
        <button
          type="button" disabled={!ready} onClick={answer(onNo)}
          className="grid min-h-28 place-items-center gap-1 rounded-3xl bg-white/14 py-3 text-2xl font-semibold transition-opacity disabled:opacity-30"
        >
          <CrossIcon className="text-5xl" />{fieldText('no', locale)}
        </button>
      </div>
      <button
        type="button" onClick={() => void speak()} disabled={playing || busy}
        className="mt-3 flex min-h-16 w-full items-center justify-center gap-3 rounded-3xl border border-white/20 text-xl font-medium disabled:opacity-60"
      >
        {playing || (readbackDoneAt === null && !autoSpeak) ? <SpeakerIcon className="text-3xl" /> : <RepeatIcon className="text-3xl" />}
        {fieldText(playing || readbackDoneAt === null ? 'playing' : 'repeat', locale)}
      </button>
    </section>
  );
}
