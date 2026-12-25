'use client';

import { Check } from 'lucide-react';
import { useEffect, useState } from 'react';
import { usePreferences } from '@/lib/api/hooks';
import type { Accent, Preferences } from '@/lib/api/types';
import { useDebounced } from '@/lib/useDebounced';
import { formatNumber } from '@/lib/format';
import { useCockpit, useErrorText, useT } from './context';
import { Overlay, Switch } from './ui_compat';

const ACCENTS: ReadonlyArray<{ id: Accent; label: string; colour: string }> = [
  { id: 'coral', label: 'Coral', colour: '#f24e5b' },
  { id: 'emerald', label: 'Emerald', colour: '#15803d' },
  { id: 'amber', label: 'Amber', colour: '#b45309' },
  { id: 'slate', label: 'Slate', colour: '#4b5563' },
];

function Wireframe({ dark }: { dark: boolean }) {
  const ink = dark ? '#5d626b' : '#c5c9cf';
  return (
    <svg viewBox="0 0 160 96" className="w-full rounded-xl" aria-hidden>
      <rect width="160" height="96" fill={dark ? '#191b1f' : '#f0f1f3'} />
      <rect x="40" y="7" width="80" height="10" rx="5" fill={dark ? '#24272d' : '#fff'} />
      <rect x="42" y="8.5" width="20" height="7" rx="3.5" fill="var(--accent)" />
      <rect x="14" y="26" width="56" height="26" rx="5" fill="#5f6267" />
      <rect x="112" y="26" width="38" height="26" rx="5" fill="#5f6267" />
      <rect x="78" y="30" width="26" height="4" rx="2" fill={ink} />
      <rect x="14" y="58" width="78" height="30" rx="5" fill="#111214" />
      <rect x="98" y="58" width="52" height="30" rx="5" fill="#111214" />
    </svg>
  );
}

/** Sends one PATCH after the thumb rests, not one per pixel. */
function Slider({ label, field, min, max, step, low, high }: { label: string; field: 'vad_threshold' | 'voice_speed'; min: number; max: number; step: number; low: string; high: string }) {
  const { preferences, update } = usePreferences();
  const saved = preferences[field];
  const [draft, setDraft] = useState<number | null>(null);
  const settled = useDebounced(draft, 400);
  const { mutate } = update;
  useEffect(() => {
    if (settled === null) return;
    mutate({ [field]: settled } as Partial<Preferences>);
    setDraft(null);
  }, [settled, field, mutate]);
  const value = draft ?? saved;
  return (
    <label className="block py-2 text-sm">
      <span className="flex justify-between">{label}<output className="num">{formatNumber(value)}</output></span>
      <input type="range" min={min} max={max} step={step} value={value} onChange={(event) => setDraft(Number(event.target.value))} className="mt-2 h-6 w-full accent-(--accent)" />
      <span className="flex justify-between text-xs opacity-80"><span>{low}</span><span>{high}</span></span>
    </label>
  );
}

export default function PreferencesModal({ onClose }: { onClose: () => void }) {
  const { t } = useT();
  const { notify } = useCockpit();
  const errorText = useErrorText();
  const { preferences, update } = usePreferences();
  const { error } = update;
  useEffect(() => {
    if (error) notify('problem', errorText(error));
  }, [error, errorText, notify]);
  const change = (next: Partial<Preferences>): void => update.mutate(next);

  return (
    <Overlay kind="modal" title={t('Preferences')} onClose={onClose}>
      <div className="space-y-5">
        <fieldset>
          <legend className="mb-2 text-sm font-medium">{t('Appearance')}</legend>
          <div className="grid grid-cols-2 gap-3">
            {(['light', 'dark'] as const).map((theme) => (
              <button key={theme} type="button" aria-pressed={preferences.theme === theme} onClick={() => change({ theme })} className={`rounded-2xl border-2 p-2 text-sm ${preferences.theme === theme ? 'border-(--accent)' : 'border-(--line)'}`}>
                <Wireframe dark={theme === 'dark'} />
                <span className="mt-2 block">{t(theme === 'light' ? 'Light' : 'Dark')}</span>
              </button>
            ))}
          </div>
        </fieldset>
        <fieldset>
          <legend className="mb-2 text-sm font-medium">{t('Accent')}</legend>
          <div className="flex gap-3">
            {ACCENTS.map(({ id, label, colour }) => (
              <button key={id} type="button" aria-label={t(label)} title={t(label)} aria-pressed={preferences.accent === id} onClick={() => change({ accent: id })} className="grid size-11 place-items-center rounded-full text-white" style={{ background: colour }}>
                {preferences.accent === id && <Check size={20} />}
              </button>
            ))}
          </div>
        </fieldset>
        <fieldset className="divide-y divide-(--line)">
          <legend className="mb-1 text-sm font-medium">{t('Voice')}</legend>
          <Switch label={t('Speak answers aloud')} checked={preferences.auto_speak} onChange={(next) => change({ auto_speak: next })} />
          <Switch label={t('Hands-free: listen again after each reply')} checked={preferences.hands_free} onChange={(next) => change({ hands_free: next })} />
          <Slider label={t('Microphone threshold')} field="vad_threshold" min={0} max={1} step={0.05} low={t('Hears quiet speech')} high={t('Ignores site noise')} />
          <Slider label={t('Voice speed')} field="voice_speed" min={0.7} max={1.4} step={0.05} low={t('Slower')} high={t('Faster')} />
        </fieldset>
      </div>
    </Overlay>
  );
}
