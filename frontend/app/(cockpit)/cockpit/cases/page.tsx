'use client';

import Link from 'next/link';
import { useState } from 'react';
import { useT } from '@/components/cockpit/context';
import { CASE_STATUS, SEVERITY } from '@/components/cockpit/labels';
import { Pill } from '@/components/cockpit/Pill';
import { ReadOnlyBadge } from '@/components/cockpit/ReadOnlyBadge';
import { AsOf, DataTable, Loaded, NotAvailable, PageTitle, Panel, Segmented } from '@/components/cockpit/ui_compat';
import { useApi, useMe } from '@/lib/api/hooks';
import type { CaseSummary, Page } from '@/lib/api/types';
import { formatDateTime, humanise } from '@/lib/format';
import { isReadOnly } from '@/lib/rbac';

const FILTERS = ['active', 'decided', 'all'] as const;
const LABEL = { active: 'Waiting', decided: 'Decided', all: 'All' } as const;

export default function CasesPage() {
  const { t, locale } = useT();
  const role = useMe().data?.role;
  const readOnly = isReadOnly(role, 'cases');
  const [state, setState] = useState<(typeof FILTERS)[number]>('active');
  const query = useApi<Page<CaseSummary>>('cases', `/cases?state=${state}`);
  return (
    <>
      <PageTitle title={t('Cases')}>{t('Records that do not agree with each other and need a person to decide.')}</PageTitle>
      <Panel
        title={t('Case list')}
        height={600}
        action={
          <div className="flex items-center gap-2">
            {readOnly && <ReadOnlyBadge />}
            <Segmented label={t('Show')} value={state} onChange={setState} options={FILTERS.map((value) => ({ value, label: t(LABEL[value]) }))} />
          </div>
        }
      >
        <Loaded query={query}>
          {(page) => (
            <>
              <p className="mb-3 rounded-xl bg-amber-500/12 px-3 py-2 text-xs text-white/85">
                {t('Owner 2-Step Approval Guard: open any case to review variance math, evidence, and site scope before confirming APPROVE or REJECT with an audit reason.')}
              </p>
              <DataTable<CaseSummary> caption={t('Case list')} rows={page.items ?? []} rowKey={(row) => row.id} empty={t('No cases here.')} columns={[
                { key: 'case', header: t('Case'), render: (row) => <Link href={`/cockpit/cases/${encodeURIComponent(row.id)}`} className="block max-w-md whitespace-normal underline-offset-4 hover:underline"><span className="font-medium">{row.title}</span><span className="num block text-xs opacity-80">{row.ref}</span></Link> },
                { key: 'site', header: t('Site'), render: (row) => row.site_name ?? <NotAvailable /> },
                { key: 'kind', header: t('Type'), render: (row) => humanise(row.kind) },
                { key: 'severity', header: t('Severity'), render: (row) => <Pill of={SEVERITY[row.severity]} /> },
                { key: 'status', header: t('Status'), render: (row) => <Pill of={CASE_STATUS[row.status]} /> },
                { key: 'updated', header: t('Updated'), render: (row) => <span className="num text-[13px]">{formatDateTime(row.updated_at, locale)}</span> },
              ]} />
              <AsOf at={page.as_of} className="mt-2 block" />
            </>
          )}
        </Loaded>
      </Panel>
    </>
  );
}
