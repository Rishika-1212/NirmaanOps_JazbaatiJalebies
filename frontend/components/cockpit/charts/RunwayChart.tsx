'use client';

import { Bar, CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { RunwayPoint } from '@/lib/api/types';
import { formatDate, formatInr, niceTicks } from '@/lib/format';
import { useT } from '../context';

const AXIS = { fill: '#c4c8ce', fontSize: 11, fontFamily: 'var(--font-mono)' } as const;

/** Projected balance as a line over the day's money out. Zero is always drawn. */
export default function RunwayChart({ points, firstDeficitDate, detailed = false }: { points: RunwayPoint[]; firstDeficitDate: string | null; detailed?: boolean }) {
  const { t, locale } = useT();
  const day = (value: string): string => formatDate(value, locale) ?? value;
  const ticks = niceTicks(points.flatMap((point) => [point.projected_inr, point.outflow_inr]).filter((value) => value !== null), detailed ? 6 : 3);
  return (
    <ResponsiveContainer width="100%" height="100%" initialDimension={{ width: 400, height: 160 }}>
      <ComposedChart data={points} margin={{ top: 8, right: 6, bottom: 0, left: 0 }} accessibilityLayer>
        {detailed && <CartesianGrid vertical={false} stroke="#ffffff" strokeOpacity={0.08} />}
        <XAxis dataKey="date" tickFormatter={day} tick={AXIS} tickLine={false} axisLine={false} minTickGap={24} />
        <YAxis width={58} tickFormatter={(value: number) => formatInr(value, true)} tick={AXIS} tickLine={false} axisLine={false}
          domain={[ticks[0] ?? 0, ticks.at(-1) ?? 1]} ticks={ticks} interval={0} />
        <Tooltip
          cursor={{ fill: '#ffffff', fillOpacity: 0.06 }}
          labelFormatter={(label) => formatDate(String(label), locale, true) ?? String(label)}
          formatter={(value, name) => [typeof value === 'number' ? formatInr(value) : t('not available'), name]}
          contentStyle={{ borderRadius: 12, border: 0, background: '#f4f5f6', color: '#111214', fontSize: 13 }}
          itemStyle={{ color: '#111214' }}
        />
        <Bar dataKey="outflow_inr" name={t('Money out')} fill="#4d5159" radius={[4, 4, 0, 0]} maxBarSize={26} isAnimationActive={false} />
        <ReferenceLine y={0} stroke="#ef4444" strokeWidth={1.5} strokeDasharray="4 4" label={{ value: '₹0', position: 'insideBottomRight', fill: '#fca5a5', fontSize: 11 }} />
        {firstDeficitDate && points.some((point) => point.date === firstDeficitDate) && <ReferenceLine x={firstDeficitDate} stroke="#ef4444" strokeOpacity={0.7} />}
        <Line dataKey="projected_inr" name={t('Projected balance')} type="linear" stroke="#ffffff" strokeWidth={2} dot={detailed ? { r: 3, fill: '#111214', stroke: '#ffffff' } : false} activeDot={{ r: 5 }} connectNulls={false} isAnimationActive={false} />
      </ComposedChart>
    </ResponsiveContainer>
  );
}
