'use client';

import { ScrollHint } from '@/components/ui/ScrollHint';
import { AddWorkerButton } from '@/components/cockpit/AddWorkerModal';
import { WorkforceOpsBar } from '@/components/cockpit/WorkforceOpsBar';
import dynamic from 'next/dynamic';
import { useCallback, useMemo, useState } from 'react';
import { useT } from '@/components/cockpit/context';
import { FATIGUE, INTERLOCK, worstInterlock } from '@/components/cockpit/labels';
import { Pill } from '@/components/cockpit/Pill';
import { ReadOnlyBadge } from '@/components/cockpit/ReadOnlyBadge';
import {
  AsOf,
  DataTable,
  Loaded,
  MathButton,
  Money,
  NotAvailable,
  PageTitle,
  Panel,
  type Column,
} from '@/components/cockpit/ui_compat';
import { useApi, useCanSeeMoney, useMe } from '@/lib/api/hooks';
import type { Assignment, WorkerRow, Workforce } from '@/lib/api/types';
import { formatNumber } from '@/lib/format';
import { canEdit, isReadOnly } from '@/lib/rbac';

const AssignmentBasisPopover = dynamic(() => import('@/components/cockpit/AssignmentBasisPopover'), {
  ssr: false,
  loading: () => <span className="inline-block h-8 w-16 rounded-full bg-current/8" />,
});

const MARK = { PASS: 'bg-emerald', HELD: 'bg-amber', REVIEW: 'bg-amber', LOCKED: 'bg-crimson' } as const;
const MAX_LEVEL = 5;

function safeRestText(row: WorkerRow, t: (key: string, params?: Record<string, string | number>) => string): string {
  const parts: string[] = [];
  if (typeof row.hours_7d === 'number' && Number.isFinite(row.hours_7d)) {
    parts.push(t('{n} h in 7 days', { n: formatNumber(row.hours_7d) }));
  }
  if (typeof row.consecutive_days === 'number' && Number.isFinite(row.consecutive_days)) {
    parts.push(t('{n} days in a row', { n: row.consecutive_days }));
  }
  return parts.join(' · ');
}

export default function WorkforcePage() {
  const { t } = useT();
  const seesMoney = useCanSeeMoney();
  const role = useMe().data?.role;
  const editable = canEdit(role, 'workforce');
  const readOnly = isReadOnly(role, 'workforce');
  const query = useApi<Workforce>('workforce', '/workforce');
  const [selectedRole, setSelectedRole] = useState('ALL');
  const [reallocateWorkerId, setReallocateWorkerId] = useState<string | null>(null);
  const clearReallocate = useCallback(() => setReallocateWorkerId(null), []);
  const handleMutated = useCallback(() => void query.refetch(), [query]);

  const money: Array<Column<Assignment>> = seesMoney
    ? [
        {
          key: 'cost',
          header: t('Labour cost'),
          numeric: true,
          render: (row) => (
            <span className="inline-flex items-center gap-1">
              <Money value={row.labour_cost_inr} />
              <MathButton traceId={row.labour_cost_trace_id} />
            </span>
          ),
        },
        {
          key: 'net',
          header: t('Net payable'),
          numeric: true,
          render: (row) => (
            <span className="inline-flex items-center gap-1">
              <Money value={row.net_payable_inr} />
              <MathButton traceId={row.net_payable_trace_id} />
            </span>
          ),
        },
      ]
    : [];

  const allWorkers = useMemo(() => query.data?.workers ?? [], [query.data?.workers]);
  const opsWorkers = useMemo(
    () =>
      allWorkers.map((w) => ({
        id: w.id,
        name: w.name,
        trade: w.trade,
        site_id: (w as WorkerRow & { site_id?: string | null }).site_id ?? null,
        site_name: w.site_name,
      })),
    [allWorkers],
  );
  const filteredWorkers = useMemo(
    () =>
      selectedRole === 'ALL'
        ? allWorkers
        : allWorkers.filter((w) => String(w.trade ?? '').trim().toUpperCase() === selectedRole),
    [allWorkers, selectedRole],
  );

  return (
    <>
      <PageTitle title={t('Workforce')}>
        {seesMoney
          ? t('Labour cost is what the work costs the project. Net payable is what the worker is owed after advances and deductions.')
          : t('Skills, assignments and rest.')}
      </PageTitle>

      <WorkforceOpsBar
        workers={opsWorkers}
        selectedRole={selectedRole}
        onRoleChange={setSelectedRole}
        onMutated={handleMutated}
        canMutate={editable}
        reallocateWorkerId={reallocateWorkerId}
        onClearReallocate={clearReallocate}
      />

      <Panel title={t('Assignments and interlocks')} height={380} action={readOnly ? <ReadOnlyBadge /> : undefined}>
        <Loaded query={query}>
          {(data) => (
            <>
              <DataTable<Assignment>
                caption={t('Assignments and interlocks')}
                rows={data.assignments ?? []}
                rowKey={(row) => row.id}
                empty={t('No assignments today.')}
                columns={[
                  { key: 'worker', header: t('Worker'), render: (row) => <span className="font-medium">{row.worker_name}</span> },
                  {
                    key: 'task',
                    header: t('Task'),
                    render: (row) => (
                      <span>
                        {row.task_title}
                        <span className="block text-xs opacity-80">{row.site_name}</span>
                      </span>
                    ),
                  },
                  { key: 'state', header: t('Interlock state'), render: (row) => <Pill of={INTERLOCK[worstInterlock(row)]} /> },
                  {
                    key: 'checks',
                    header: t('Checks'),
                    render: (row) => (
                      <ul className="grid max-w-md grid-cols-2 gap-x-4 gap-y-0.5 whitespace-normal text-[13px]">
                        {(row.interlocks ?? []).map((check) => (
                          <li key={check.key} className="flex items-baseline gap-2">
                            <span aria-hidden className={`size-2 shrink-0 rounded-full ${MARK[check.state]}`} />
                            <span>
                              {check.label}
                              <span className="sr-only">: {t(INTERLOCK[check.state][0])}</span>
                              {check.state !== 'PASS' && check.reason && (
                                <span className="block text-xs opacity-85">{check.reason}</span>
                              )}
                            </span>
                          </li>
                        ))}
                      </ul>
                    ),
                  },
                  {
                    key: 'basis',
                    header: t('Basis'),
                    render: (row) => <AssignmentBasisPopover assignmentId={row.id} workerName={row.worker_name} />,
                  },
                  ...money,
                ]}
              />
              <AsOf at={data.as_of} className="mt-2 block" />
            </>
          )}
        </Loaded>
      </Panel>

      <Panel title={t('Skill matrix and rest')} height={460} className="relative mt-2.5 sticky-first-col" action={readOnly ? <ReadOnlyBadge /> : undefined}>
        <Loaded query={query}>
          {(data) => (
            <DataTable<WorkerRow>
              caption={t('Skill matrix and rest')}
              stickyFirstCol
              rows={filteredWorkers}
              rowKey={(row) => row.id}
              empty={selectedRole === 'ALL' ? t('No workers have been added.') : t('No workers match this role filter.')}
              columns={[
                {
                  key: 'name',
                  header: t('Worker'),
                  render: (row) => (
                    <span className="block min-w-36">
                      <span className="font-medium">{row.name}</span>
                      <span className="flex flex-wrap items-center gap-2 text-xs opacity-80">
                        <span>{[row.trade, row.site_name].filter(Boolean).join(' · ')}</span>
                        {editable && (
                          <button
                            type="button"
                            onClick={() => setReallocateWorkerId(row.id)}
                            className="rounded-full bg-white/10 px-2 py-0.5 text-[10px] font-semibold text-white/90 hover:bg-(--accent)"
                          >
                            {t('Reallocate')}
                          </button>
                        )}
                      </span>
                    </span>
                  ),
                },
                {
                  key: 'fatigue',
                  header: t('Rest'),
                  render: (row) => {
                    const summary = safeRestText(row, t);
                    return (
                      <span className="block min-w-32">
                        {row.fatigue && FATIGUE[row.fatigue] ? <Pill of={FATIGUE[row.fatigue]} /> : <NotAvailable />}
                        {summary && <span className="num mt-0.5 block text-xs opacity-85">{summary}</span>}
                      </span>
                    );
                  },
                },
                ...(data.skills ?? []).map(
                  (skill): Column<WorkerRow> => ({
                    key: skill.id,
                    header: skill.label,
                    render: (row) => <SkillLevel level={row.skills?.[skill.id]} />,
                  }),
                ),
              ]}
            />
          )}
        </Loaded>
        <div className="pointer-events-none absolute bottom-3 right-3 z-20">
          <ScrollHint axis="both" label="SCROLL" />
        </div>
      </Panel>

      {editable && <AddWorkerButton onAdded={handleMutated} />}
    </>
  );
}

function SkillLevel({ level }: { level: number | undefined }) {
  const { t } = useT();
  if (typeof level !== 'number' || !Number.isFinite(level)) {
    return (
      <span className="text-xs opacity-80" title={t('Not assessed')}>
        –
      </span>
    );
  }
  return (
    <span className="flex gap-0.5" role="img" aria-label={t('Level {n} of {max}', { n: level, max: MAX_LEVEL })}>
      {Array.from({ length: MAX_LEVEL }, (_, index) => (
        <span key={index} className={`h-4 w-1.5 rounded-sm ${index < level ? 'bg-(--accent)' : 'bg-white/16'}`} />
      ))}
    </span>
  );
}
