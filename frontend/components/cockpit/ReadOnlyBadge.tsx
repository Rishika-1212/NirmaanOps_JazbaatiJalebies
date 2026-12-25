'use client';

import { Lock } from 'lucide-react';
import { useT } from './context';

export function ReadOnlyBadge({
  tone = 'obsidian',
  className = '',
}: {
  tone?: 'obsidian' | 'paper';
  className?: string;
}) {
  const { t } = useT();
  const styles =
    tone === 'paper'
      ? 'border-obsidian/15 bg-obsidian/6 text-obsidian/75'
      : 'border-white/18 bg-white/10 text-white/85';
  return (
    <span
      className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-0.5 text-[11px] font-medium tracking-wide ${styles} ${className}`}
    >
      <Lock size={11} aria-hidden className="text-(--accent)" />
      {t('Read only')}
    </span>
  );
}
