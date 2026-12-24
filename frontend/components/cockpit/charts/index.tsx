'use client';

import dynamic from 'next/dynamic';
import { SkeletonRows } from '../ui_compat';

/** Recharts loads in its own chunk, after the page is already usable. */
const loading = () => <SkeletonRows />;
export const RunwayChart = dynamic(() => import('./RunwayChart'), { ssr: false, loading });
export const PriceChart = dynamic(() => import('./PriceChart'), { ssr: false, loading });
export const CapacityChart = dynamic(() => import('./CapacityChart'), { ssr: false, loading });

/** A trace of recent values. Drawn only when the server sent at least two. */
export function Sparkline({ series, tone }: { series: number[] | null | undefined; tone: 'good' | 'warn' }) {
  if (!series || series.length < 2) return null;
  const low = Math.min(...series);
  const span = Math.max(...series) - low || 1;
  const points = series.map((value, index) => `${((index / (series.length - 1)) * 78 + 1).toFixed(1)},${(33 - ((value - low) / span) * 30).toFixed(1)}`).join(' ');
  const colour = tone === 'good' ? '#4ade80' : '#fbbf24';
  return (
    <svg viewBox="0 0 80 36" className="h-9 w-20 shrink-0" aria-hidden>
      <polygon points={`1,36 ${points} 79,36`} fill={colour} opacity={0.16} />
      <polyline points={points} fill="none" stroke={colour} strokeWidth={1.8} strokeLinejoin="round" />
    </svg>
  );
}
