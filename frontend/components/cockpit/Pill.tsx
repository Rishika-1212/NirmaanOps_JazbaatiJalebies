'use client';

import { useT } from './context';
import { StatusPill, type Tone } from './ui_compat';

export function Pill({ of }: { of: readonly [string, Tone] }) {
  const { t } = useT();
  return <StatusPill tone={of[1]}>{t(of[0])}</StatusPill>;
}
