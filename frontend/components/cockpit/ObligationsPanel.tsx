'use client';

import { useState } from 'react';
import { useApi, useMe } from '@/lib/api/hooks';
import type { Obligation, ObligationList } from '@/lib/api/types';
import { formatDate } from '@/lib/format';
import { canViewFinance } from '@/lib/rbac';
import { useT } from './context';
import { BLAST, INTERLOCK } from './labels';
import { Pill } from './Pill';
import { AsOf, DataTable, Loaded, Money, NotAvailable, Panel, Segmented } from './ui_compat';

const WINDOWS = ['all', 'daily', 'weekly', 'monthly'] as const;
const WINDOW_LABEL = { all: 'All', daily: 'Daily', weekly: 'Weekly', monthly: 'Monthly' } as const;

export function ObligationsPanel({ height, className }: { height: number; className?: string }) {
  const role = useMe().data?.role;
  if (!canViewFinance(role)) return null;
  return <ObligationsPanelInner height={height} className={className} />;
}

function ObligationsPanelInner({ height, className }: { height: number; className?: string }) {
  const { t, locale } = useT();
  const [range, setRange] = useState<(typeof WINDOWS)[number]>('all');
  const query = useApi<ObligationList>('obligations', `/obligations?window=${range}`);
  return (
    <Panel title={t('Pending Obligations')} height={height} className={className}
      action={<Segmented label={t('Due within')} value={range} onChange={setRange} options={WINDOWS.map((value) => ({ value, label: t(WINDOW_LABEL[value]) }))} />}>
      <Loaded query={query}>
        {(list) => (
          <>
            <DataTable<Obligation> caption={t('Pending Obligations')} rows={list.items} rowKey={(row) => row.id} empty={t('Nothing is due in this period.')} columns={[
              { key: 'party', header: t('Party / voucher'), render: (row) => <span>{row.party}{row.voucher_ref && <span className="num block text-xs opacity-80">{row.voucher_ref}</span>}</span> },
              { key: 'amount', header: t('Amount'), numeric: true, render: (row) => <Money value={row.amount_inr} /> },
              { key: 'due', header: t('Due date'), render: (row) => formatDate(row.due_date, locale) ?? <NotAvailable /> },
              { key: 'blast', header: t('Blast radius'), render: (row) => (
                <span className="block max-w-56 whitespace-normal"><Pill of={BLAST[row.blast_radius]} />{row.do_not_defer && <strong className="ml-2 whitespace-nowrap text-[13px] font-medium text-red-300">{t('do not defer')}</strong>}{row.blast_note && <span className="block text-xs opacity-80">{row.blast_note}</span>}</span>
              ) },
              { key: 'interlock', header: t('Interlock state'), render: (row) => <span className="block max-w-44 whitespace-normal"><Pill of={INTERLOCK[row.interlock_state]} />{row.interlock_reason && <span className="block text-xs opacity-80">{row.interlock_reason}</span>}</span> },
            ]} />
            <AsOf at={list.as_of} className="mt-2 block" />
          </>
        )}
      </Loaded>
    </Panel>
  );
}
