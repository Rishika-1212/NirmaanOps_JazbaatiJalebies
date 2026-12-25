'use client';

import { SlidersHorizontal } from 'lucide-react';
import { RunwayPanel } from '@/components/cockpit/charts/panels';
import { useCockpit, useT } from '@/components/cockpit/context';
import { MOVEMENT } from '@/components/cockpit/labels';
import { ObligationsPanel } from '@/components/cockpit/ObligationsPanel';
import { Pill } from '@/components/cockpit/Pill';
import { ReadOnlyBadge } from '@/components/cockpit/ReadOnlyBadge';
import { AsOf, Button, DataTable, Figure, Loaded, Money, MoneyGate, NotAvailable, PageTitle, Panel } from '@/components/cockpit/ui_compat';
import { useApi, useMe } from '@/lib/api/hooks';
import type { CashMovement, CashRunway } from '@/lib/api/types';
import { formatDate } from '@/lib/format';
import { canEdit, isReadOnly } from '@/lib/rbac';

export default function CashPage() {
  return <MoneyGate><Cash /></MoneyGate>;
}

function Cash() {
  const { t, locale } = useT();
  const { open } = useCockpit();
  const role = useMe().data?.role;
  const canEditAssumptions = canEdit(role, 'assumptions');
  const readOnly = isReadOnly(role, 'cash');
  const query = useApi<CashRunway>('cash', '/cash/runway?days=14');
  return (
    <>
      <PageTitle
        title={t('Cash')}
        actions={
          canEditAssumptions ? (
            <Button look="dark" onClick={() => open({ kind: 'assumptions' })}><SlidersHorizontal size={15} />{t('Assumptions')}</Button>
          ) : readOnly ? (
            <ReadOnlyBadge tone="paper" />
          ) : undefined
        }
      >
        {t('Expected money is not counted as money in hand.')}
      </PageTitle>
      <div className="grid gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
        <Panel title={t('Verified in hand')} tone="kpi" height={150}><Loaded query={query}>{(data) => <Figure metric={data.verified} size="text-3xl" />}</Loaded></Panel>
        <Panel title={t('Expected, not received')} tone="kpi" height={150}><Loaded query={query}>{(data) => <Figure metric={data.expected} size="text-3xl" />}</Loaded></Panel>
        {/* The label comes from the payroll settings, whichever day that is. */}
        <Panel title={query.data?.next_payroll_label ?? t('Next payroll')} tone="kpi" height={150}>
          <Loaded query={query}>{(data) => <><Figure metric={data.next_payroll} size="text-3xl" /><p className="text-sm">{formatDate(data.next_payroll_date, locale, true) ?? t('date not available')}</p></>}</Loaded>
        </Panel>
        <Panel title={t('First projected deficit')} tone="kpi" height={150}>
          <Loaded query={query}>{(data) => <><p className="text-3xl">{data.first_deficit_date ? formatDate(data.first_deficit_date, locale, true) : t('None in 14 days')}</p><AsOf at={data.as_of} /></>}</Loaded>
        </Panel>
      </div>
      <RunwayPanel query={query} height={400} detailed className="mt-2.5" />
      <div className="mt-2.5 grid gap-2.5 2xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <ObligationsPanel height={420} />
        <Panel title={t('Money coming in')} height={420}>
          <Loaded query={query}>
            {(data) => (
              <>
                <DataTable<CashMovement> caption={t('Money coming in')} rows={data.movements} rowKey={(row) => row.id} empty={t('No receipts are recorded or expected.')} columns={[
                  { key: 'party', header: t('From'), render: (row) => row.party },
                  { key: 'amount', header: t('Amount'), numeric: true, render: (row) => <Money value={row.amount_inr} /> },
                  { key: 'date', header: t('Date'), render: (row) => formatDate(row.date, locale) ?? <NotAvailable /> },
                  { key: 'status', header: t('Status'), render: (row) => <Pill of={MOVEMENT[row.status]} /> },
                ]} />
                <AsOf at={data.as_of} className="mt-2 block" />
              </>
            )}
          </Loaded>
        </Panel>
      </div>
    </>
  );
}
