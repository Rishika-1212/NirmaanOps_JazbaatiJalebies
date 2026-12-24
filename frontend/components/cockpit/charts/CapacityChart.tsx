'use client';

import { Bar, BarChart, LabelList, ResponsiveContainer, XAxis, YAxis } from 'recharts';
import type { CapacityRow } from '@/lib/api/types';
import { formatNumber } from '@/lib/format';

/** Percentages of the same whole, so the axis always runs from 0 to 100 or more. */
export default function CapacityChart({ rows }: { rows: CapacityRow[] }) {
  const top = Math.max(100, ...rows.map((row) => row.percent ?? 0));
  return (
    <ResponsiveContainer width="100%" height="100%" initialDimension={{ width: 300, height: 160 }}>
      <BarChart data={rows} margin={{ top: 24, right: 0, bottom: 0, left: 0 }} barCategoryGap="6%" accessibilityLayer>
        <defs><linearGradient id="capacity-fill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#ffffff" /><stop offset="100%" stopColor="#f24e5b" /></linearGradient></defs>
        <XAxis dataKey="label" tick={{ fill: '#ffffff', fontSize: 12 }} tickLine={false} axisLine={false} interval={0} />
        <YAxis hide domain={[0, top]} />
        <Bar dataKey="percent" fill="url(#capacity-fill)" radius={[6, 6, 2, 2]} maxBarSize={90} isAnimationActive={false}>
          <LabelList dataKey="percent" position="top" fill="#ffffff" fontSize={16} formatter={(value) => (typeof value === 'number' ? `${formatNumber(value)}%` : '')} />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}
