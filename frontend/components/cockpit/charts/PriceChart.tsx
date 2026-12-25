'use client';

import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { PriceHistory } from '@/lib/api/types';
import { formatDate, formatInr } from '@/lib/format';
import { useT } from '../context';

const AXIS = { fill: '#c4c8ce', fontSize: 11, fontFamily: 'var(--font-mono)' } as const;

/** One line, because purchases are few; the vendor is named in the tooltip. */
export default function PriceChart({ history }: { history: PriceHistory }) {
  const { t, locale } = useT();
  return (
    <ResponsiveContainer width="100%" height="100%" initialDimension={{ width: 400, height: 200 }}>
      <LineChart data={history.points} margin={{ top: 8, right: 10, bottom: 0, left: 0 }} accessibilityLayer>
        <CartesianGrid vertical={false} stroke="#ffffff" strokeOpacity={0.08} />
        <XAxis dataKey="date" tickFormatter={(value: string) => formatDate(value, locale) ?? value} tick={AXIS} tickLine={false} axisLine={false} minTickGap={24} />
        <YAxis width={58} domain={[0, 'auto']} tickFormatter={(value: number) => formatInr(value, true)} tick={AXIS} tickLine={false} axisLine={false} />
        <Tooltip
          labelFormatter={(label, payload) => {
            const point = payload[0]?.payload as PriceHistory['points'][number] | undefined;
            return [formatDate(String(label), locale), point?.vendor_name].filter(Boolean).join(' · ');
          }}
          formatter={(value) => [typeof value === 'number' ? `${formatInr(value)} / ${history.unit}` : t('not available'), t('Price')]}
          contentStyle={{ borderRadius: 12, border: 0, background: '#f4f5f6', color: '#111214', fontSize: 13 }}
          itemStyle={{ color: '#111214' }}
        />
        <Line dataKey="price_inr" type="linear" stroke="#f24e5b" strokeWidth={2} dot={{ r: 3.5, fill: '#111214', stroke: '#f24e5b', strokeWidth: 2 }} connectNulls={false} isAnimationActive={false} />
      </LineChart>
    </ResponsiveContainer>
  );
}
