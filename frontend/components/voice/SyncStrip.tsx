'use client';

import Link from 'next/link';
import type { Locale } from '@/lib/api/types';
import { fieldText, type FieldKey } from '@/lib/field/strings';
import type { Draft, DraftStatus } from '@/lib/offline/db';
import { AlertIcon, CloudUpIcon, OfficeIcon, PhoneIcon } from './icons';

export const STATUS_VIEW: Record<DraftStatus, { key: FieldKey; Icon: typeof AlertIcon; tone: string }> = {
  NEEDS_ATTENTION: { key: 'needsAttention', Icon: AlertIcon, tone: 'text-amber' },
  WAITING_TO_SYNC: { key: 'waitingToSync', Icon: CloudUpIcon, tone: 'text-white' },
  SAVED_ON_PHONE: { key: 'savedOnPhone', Icon: PhoneIcon, tone: 'text-white' },
  RECORDED_CENTRALLY: { key: 'recordedCentrally', Icon: OfficeIcon, tone: 'text-emerald' },
};
const ORDER = Object.keys(STATUS_VIEW) as DraftStatus[];

/** `compact` shows the one state that matters most; otherwise all four. */
export function SyncStrip({ drafts, locale, compact = false }: { drafts: Draft[]; locale: Locale; compact?: boolean }) {
  const counts = ORDER.map((status) => ({ status, count: drafts.filter((d) => d.status === status).length }));
  if (compact) {
    const top = counts.find((entry) => entry.count > 0);
    return (
      <div className="flex h-13 justify-center" role="status">
        {top && <Link href="/field/drafts" className="flex items-center rounded-full bg-obsidian-2 px-5"><Entry {...top} locale={locale} /></Link>}
      </div>
    );
  }
  return (
    <ul className="grid grid-cols-2 gap-2">
      {counts.map((entry) => (
        <li key={entry.status} className={`flex min-h-16 items-center rounded-2xl bg-obsidian-2 px-3 ${entry.count === 0 ? 'opacity-60' : ''}`}>
          <Entry {...entry} locale={locale} />
        </li>
      ))}
    </ul>
  );
}

function Entry({ status, count, locale }: { status: DraftStatus; count: number; locale: Locale }) {
  const { key, Icon, tone } = STATUS_VIEW[status];
  return (
    <span className={`flex items-center gap-2 text-lg leading-tight ${tone}`}>
      <Icon className="shrink-0 text-2xl" />
      <span className="num text-xl font-semibold">{count}</span>
      <span>{fieldText(key, locale)}</span>
    </span>
  );
}
