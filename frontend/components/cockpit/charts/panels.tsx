'use client';

import type { UseQueryResult } from '@tanstack/react-query';
import type { CapacityRow, CashRunway } from '@/lib/api/types';
import { formatDate, formatNumber } from '@/lib/format';
import { useT } from '../context';
import { DataTable, Empty, Loaded, Money, NotAvailable } from '../ui_compat';
import { ChartPanel } from './ChartPanel';
import { CapacityChart, RunwayChart } from './index';

export function CapacityPanel<T>({ query, pick, title, height, href, className }: { query: UseQueryResult<T, Error>; pick: (data: T) => { as_of: string | null; rows: CapacityRow[] }; title: string; height: number; href?: string; className?: string }) {
  const { t } = useT();
  const nothing = t('No sites have reported yet.');
  return (
    <ChartPanel title={title} tone="kpi" height={height} className={className} {...(href ? { href } : {})} asOf={query.data ? pick(query.data).as_of : null}
      chart={<Loaded query={query}>{(data) => pick(data).rows.length === 0 ? <Empty>{nothing}</Empty> : <CapacityChart rows={pick(data).rows} />}</Loaded>}
      table={<Loaded query={query}>{(data) => (
        <DataTable caption={title} rows={pick(data).rows} rowKey={(row) => row.id} empty={nothing} columns={[
          { key: 'label', header: t('Site'), render: (row) => row.label },
          { key: 'percent', header: t('Share'), numeric: true, render: (row) => row.percent === null ? <NotAvailable /> : <span className="num">{formatNumber(row.percent)}%</span> },
        ]} />
      )}</Loaded>}
    />
  );
}

export function RunwayPanel({ query, height, detailed, href, className }: { query: UseQueryResult<CashRunway, Error>; height: number; detailed?: boolean; href?: string; className?: string }) {
  const { t, locale } = useT();
  const nothing = t('No cash projection is available.');
  return (
    <ChartPanel title={t('14-Day Cash Runway')} height={height} className={className} {...(href ? { href } : {})} asOf={query.data?.as_of} traceId={query.data?.trace_id ?? null}
      chart={<Loaded query={query}>{(data) => data.points.length === 0 ? <Empty>{nothing}</Empty> : <RunwayChart points={data.points} firstDeficitDate={data.first_deficit_date} {...(detailed ? { detailed } : {})} />}</Loaded>}
      table={<Loaded query={query}>{(data) => (
        <DataTable caption={t('14-Day Cash Runway')} rows={data.points} rowKey={(row) => row.date} empty={nothing} columns={[
          { key: 'date', header: t('Date'), render: (row) => <span className="num">{formatDate(row.date, locale, true)}</span> },
          { key: 'in', header: t('Money in'), numeric: true, render: (row) => <Money value={row.inflow_inr} /> },
          { key: 'out', header: t('Money out'), numeric: true, render: (row) => <Money value={row.outflow_inr} /> },
          { key: 'balance', header: t('Projected balance'), numeric: true, render: (row) => <Money value={row.projected_inr} /> },
        ]} />
      )}</Loaded>}
    />
  );
}
