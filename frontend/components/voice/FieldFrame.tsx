'use client';

import Link from 'next/link';
import type { ReactNode } from 'react';
import { unlockAudio } from '@/lib/audio/recorder';
import type { Locale } from '@/lib/api/types';
import { fieldText } from '@/lib/field/strings';
import { useFieldSession } from '@/lib/field/session';
import { AlertIcon, BackIcon } from './icons';

const LANGUAGES: Array<{ id: Locale; label: string }> = [
  { id: 'mr', label: 'मराठी' },
  { id: 'hi', label: 'हिं' },
  { id: 'en', label: 'EN' },
];

/** Language pill, connection notice and page body. There is no menu. */
export function FieldFrame({ children, back }: { children: ReactNode; back?: string }) {
  const { locale, setLocale, online, syncSignedOut, state, reload, context } = useFieldSession();
  return (
    <main className="relative mx-auto flex min-h-dvh w-full max-w-md flex-col overflow-x-clip bg-obsidian px-5 pb-[max(1.25rem,env(safe-area-inset-bottom))] pt-[max(1rem,env(safe-area-inset-top))] text-[18px] text-white">
      <header className="flex h-14 shrink-0 items-center justify-between gap-3">
        {back ? (
          <Link href={back} aria-label={fieldText('back', locale)} className="grid size-14 place-items-center rounded-full bg-obsidian-2 text-3xl"><BackIcon /></Link>
        ) : (
          <span className="max-w-32 truncate text-lg text-white/85">{context?.site?.name}</span>
        )}
        <div role="group" aria-label="Language" className="flex rounded-full bg-obsidian-2 p-1">
          {LANGUAGES.map(({ id, label }) => (
            <button
              key={id} type="button" lang={id} aria-pressed={locale === id}
              onClick={() => { unlockAudio(); setLocale(id); }}
              className={`h-12 min-w-14 rounded-full px-3 text-lg ${locale === id ? 'bg-white font-semibold text-obsidian' : 'text-white/85'}`}
            >
              {label}
            </button>
          ))}
        </div>
      </header>
      {(!online || syncSignedOut) && (
        <p role="status" className="mt-3 flex items-center gap-3 rounded-2xl bg-amber/15 px-4 py-3 text-lg text-amber">
          <AlertIcon className="shrink-0 text-2xl" />
          {syncSignedOut && online
            ? <a href="/login" className="underline underline-offset-4">{fieldText('signInAgain', locale)}</a>
            : fieldText('offline', locale)}
        </p>
      )}
      {state === 'ready' ? children : (
        <div className="grid flex-1 place-content-center gap-5 text-center text-xl">
          {state === 'loading' && <p>{fieldText('loading', locale)}</p>}
          {state === 'signed_out' && <a href="/login" className="rounded-3xl bg-coral px-8 py-5 font-semibold">{fieldText('signInAgain', locale)}</a>}
          {state === 'unavailable' && (
            <>
              <p>{fieldText('noMaterials', locale)}</p>
              <button type="button" onClick={reload} className="rounded-3xl bg-white/14 px-8 py-5 font-semibold">{fieldText('sendAgain', locale)}</button>
            </>
          )}
        </div>
      )}
    </main>
  );
}
