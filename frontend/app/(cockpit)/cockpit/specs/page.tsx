'use client';

import { Plus } from 'lucide-react';
import { useState } from 'react';
import { useCockpit, useErrorText, useT } from '@/components/cockpit/context';
import { SPEC_STATUS } from '@/components/cockpit/labels';
import { Pill } from '@/components/cockpit/Pill';
import { ReadOnlyBadge } from '@/components/cockpit/ReadOnlyBadge';
import {
  Button,
  Empty,
  Labelled,
  Loaded,
  NotAvailable,
  Overlay,
  PageTitle,
  Panel,
  Select,
  TextInput,
  Warning,
} from '@/components/cockpit/ui_compat';
import { useAction, useApi, useMe } from '@/lib/api/hooks';
import type { DocumentLine, SpecVersion } from '@/lib/api/types';
import { formatDateTime } from '@/lib/format';
import { canEdit, isReadOnly } from '@/lib/rbac';

const TOPICS = ['specs', 'sites', 'workforce', 'audit'];

const VALID_SPEC_STATUS = new Set<SpecVersion['status']>(['DRAFT', 'SUBMITTED', 'APPROVED', 'SUPERSEDED']);

function normalizeSpec(raw: SpecVersion | Record<string, unknown>): SpecVersion {
  if ('spec_code' in raw && Array.isArray(raw.parameters)) {
    const status = VALID_SPEC_STATUS.has(raw.status as SpecVersion['status'])
      ? (raw.status as SpecVersion['status'])
      : 'DRAFT';
    return { ...(raw as SpecVersion), status };
  }
  const rec = raw as Record<string, unknown>;
  const rawStatus = String(rec.status ?? 'DRAFT');
  const status: SpecVersion['status'] = VALID_SPEC_STATUS.has(rawStatus as SpecVersion['status'])
    ? (rawStatus as SpecVersion['status'])
    : 'DRAFT';
  const grade = String(rec.grade ?? 'SPEC');
  const scopeType = rec.scope_type ? String(rec.scope_type) : null;
  const versionNo = Number(rec.version ?? 1);
  const params: DocumentLine[] = [
    { label: 'Cement (kg/m³)', value: rec.cement_kg_per_m3 != null ? String(rec.cement_kg_per_m3) : null },
    { label: 'Wastage min (%)', value: rec.wastage_min_pct != null ? String(rec.wastage_min_pct) : null },
    { label: 'Wastage max (%)', value: rec.wastage_max_pct != null ? String(rec.wastage_max_pct) : null },
    { label: 'Curing (days)', value: rec.curing_days != null ? String(rec.curing_days) : null },
  ];
  return {
    id: String(rec.id ?? ''),
    spec_code: grade,
    title: scopeType ? `${grade} (${scopeType})` : grade,
    version_no: Number.isFinite(versionNo) ? versionNo : 1,
    version: Number.isFinite(versionNo) ? versionNo : 1,
    status,
    element: scopeType,
    parameters: params,
    change_note: null,
    approved_by: rec.approved_by ? String(rec.approved_by) : null,
    approved_at: rec.approved_at ? String(rec.approved_at) : null,
    updated_at: String(rec.updated_at ?? rec.created_at ?? new Date().toISOString()),
  };
}

export default function SpecsPage() {
  const { t } = useT();
  const role = useMe().data?.role;
  const canCreate = canEdit(role, 'specs');
  const readOnly = isReadOnly(role, 'specs');
  const query = useApi<SpecVersion[] | { items: Array<SpecVersion | Record<string, unknown>> }>('specs', '/specs');
  const [code, setCode] = useState<string | null>(null);
  const [versionId, setVersionId] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);

  const rawList = Array.isArray(query.data) ? query.data : query.data?.items ?? [];
  const all = rawList.map(normalizeSpec);
  const codes = [...new Set(all.map((spec) => spec.spec_code))];
  const activeCode = code ?? codes[0] ?? null;
  const versions = all.filter((spec) => spec.spec_code === activeCode).sort((a, b) => b.version_no - a.version_no);
  const selected = versions.find((spec) => spec.id === versionId) ?? versions[0];

  return (
    <>
      <PageTitle
        title={t('Specs')}
        actions={
          canCreate ? (
            <Button look="primary" onClick={() => setAdding(true)}>
              <Plus size={15} />
              {t('Add spec')}
            </Button>
          ) : undefined
        }
      >
        {t('Only an engineer can approve. An approved version is never changed; a new one replaces it.')}
      </PageTitle>
      <div className="grid gap-2.5 xl:grid-cols-[340px_minmax(0,1fr)]">
        <Panel title={t('Specifications')} height={600}>
          <Loaded query={query}>
            {() =>
              codes.length === 0 ? (
                <div className="grid h-full place-content-center justify-items-center gap-3 text-center text-sm">
                  <p className="opacity-80">{t('No specifications yet.')}</p>
                  {canCreate && (
                    <Button small look="light" onClick={() => setAdding(true)}>
                      <Plus size={14} />
                      {t('Add first spec')}
                    </Button>
                  )}
                </div>
              ) : (
                <ul className="space-y-1.5">
                  {codes.map((item) => {
                    const latest = all
                      .filter((spec) => spec.spec_code === item)
                      .reduce((best, spec) => (spec.version_no > best.version_no ? spec : best));
                    return (
                      <li key={item}>
                        <button
                          type="button"
                          aria-pressed={item === activeCode}
                          onClick={() => {
                            setCode(item);
                            setVersionId(null);
                          }}
                          className={`w-full rounded-2xl p-3 text-left text-sm ${item === activeCode ? 'bg-white/14' : 'hover:bg-white/7'}`}
                        >
                          <span className="block font-medium">{latest.title}</span>
                          <span className="mt-1 flex items-center justify-between gap-2">
                            <span className="num text-xs opacity-85">
                              {item} · v{latest.version_no}
                            </span>
                            <Pill of={SPEC_STATUS[latest.status]} />
                          </span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )
            }
          </Loaded>
        </Panel>
        <Panel
          title={selected ? `${selected.title}, v${selected.version_no}` : t('Specification')}
          tone="paper"
          height={600}
          action={readOnly ? <ReadOnlyBadge tone="paper" /> : undefined}
        >
          <Loaded query={query}>
            {() =>
              selected ? (
                <SpecView key={selected.id} spec={selected} versions={versions} onChoose={setVersionId} />
              ) : (
                <Empty>{t('Choose a specification or add a new version.')}</Empty>
              )
            }
          </Loaded>
        </Panel>
      </div>
      {adding && <AddSpecModal onClose={() => setAdding(false)} />}
    </>
  );
}

function SpecView({ spec, versions, onChoose }: { spec: SpecVersion; versions: SpecVersion[]; onChoose: (id: string) => void }) {
  const { t, locale } = useT();
  const { notify } = useCockpit();
  const errorText = useErrorText();
  const approve = useAction(TOPICS);
  const role = useMe().data?.role;
  const isEngineer = canEdit(role, 'specs_approve');
  const previous = versions.find((item) => item.version_no < spec.version_no);
  const waiting = spec.status === 'SUBMITTED' || spec.status === 'DRAFT';

  return (
    <div className="space-y-5 text-sm">
      <div className="flex flex-wrap gap-2" role="group" aria-label={t('Versions')}>
        {versions.map((item) => (
          <Button key={item.id} small look={item.id === spec.id ? 'dark' : 'outline'} aria-pressed={item.id === spec.id} onClick={() => onChoose(item.id)}>
            <span className="num">v{item.version_no}</span>
          </Button>
        ))}
      </div>
      <dl className="flex flex-wrap gap-x-8 gap-y-2">
        <div>
          <dt className="text-xs opacity-85">{t('Status')}</dt>
          <dd><Pill of={SPEC_STATUS[spec.status]} /></dd>
        </div>
        <div>
          <dt className="text-xs opacity-85">{t('Element')}</dt>
          <dd>{spec.element ?? <NotAvailable />}</dd>
        </div>
        <div>
          <dt className="text-xs opacity-85">{t('Updated')}</dt>
          <dd className="num">{formatDateTime(spec.updated_at, locale)}</dd>
        </div>
        <div>
          <dt className="text-xs opacity-85">{t('Approved by')}</dt>
          <dd>
            {spec.approved_by ?? '–'} {spec.approved_at && <span className="num opacity-85">{formatDateTime(spec.approved_at, locale)}</span>}
          </dd>
        </div>
      </dl>
      {spec.change_note && <p className="max-w-prose leading-relaxed">{spec.change_note}</p>}
      <table className="w-full max-w-2xl text-left">
        <thead className="text-xs opacity-85">
          <tr>
            <th className="py-1 font-medium">{t('Parameter')}</th>
            <th className="font-medium">{t('Value')}</th>
            {previous && <th className="font-medium">v{previous.version_no}</th>}
          </tr>
        </thead>
        <tbody>
          {spec.parameters.map((line) => {
            const before = previous?.parameters.find((item) => item.label === line.label)?.value;
            const changed = previous !== undefined && before !== line.value;
            return (
              <tr key={line.label} className="border-t border-(--line)">
                <th scope="row" className="py-2 font-normal">{line.label}</th>
                <td className="num">
                  <span className={changed ? 'rounded bg-emerald/18 px-1.5 py-0.5' : ''}>{line.value ?? <NotAvailable />}</span>
                </td>
                {previous && <td className="num opacity-85">{before ?? '–'}</td>}
              </tr>
            );
          })}
        </tbody>
      </table>
      {approve.error && <Warning>{errorText(approve.error)}</Warning>}
      {waiting &&
        (isEngineer ? (
          <Button
            look="primary"
            pending={approve.isPending}
            onClick={() =>
              approve.mutate(
                { path: `/specs/${encodeURIComponent(spec.id)}/approve`, body: { expected_version: spec.version } },
                { onSuccess: () => notify('ok', t('Version approved.')) },
              )
            }
          >
            {t('Approve this version')}
          </Button>
        ) : (
          <p className="opacity-85">{t('Waiting for an engineer to approve this version.')}</p>
        ))}
    </div>
  );
}

function AddSpecModal({ onClose }: { onClose: () => void }) {
  const { t } = useT();
  const { notify } = useCockpit();
  const errorText = useErrorText();
  const create = useAction(TOPICS);
  const sites = useApi<Array<{ id: string; name: string }> | { items: Array<{ id: string; name: string }> }>('sites', '/sites');
  const siteRows = Array.isArray(sites.data) ? sites.data : sites.data?.items ?? [];
  const [scopeId, setScopeId] = useState(siteRows[0]?.id ?? '');
  const [grade, setGrade] = useState('M20');
  const [cement, setCement] = useState('400');
  const [wastageMin, setWastageMin] = useState('2');
  const [wastageMax, setWastageMax] = useState('5');
  const [curingDays, setCuringDays] = useState('14');

  const activeScopeId = scopeId || siteRows[0]?.id || '';
  const ready = Boolean(activeScopeId) && Boolean(grade.trim()) && Number(cement) > 0 && Number(curingDays) > 0;

  const submit = () => {
    create.mutate(
      {
        path: '/specs',
        body: {
          scope_type: 'SITE',
          scope_id: activeScopeId,
          grade: grade.trim().toUpperCase(),
          cement_kg_per_m3: String(cement),
          wastage_min_pct: String(wastageMin),
          wastage_max_pct: String(wastageMax),
          curing_days: Number(curingDays),
        },
      },
      {
        onSuccess: () => {
          notify('ok', t('Draft spec created.'));
          onClose();
        },
      },
    );
  };

  return (
    <Overlay
      kind="modal"
      title={t('Add specification')}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>{t('Cancel')}</Button>
          <Button look="primary" disabled={!ready} pending={create.isPending} onClick={submit}>
            {t('Create draft')}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        {siteRows.length > 0 ? (
          <Labelled label={t('Site')}>
            <Select value={activeScopeId} onChange={(e) => setScopeId(e.target.value)}>
              {siteRows.map((s) => (
                <option key={s.id} value={s.id}>{s.name}</option>
              ))}
            </Select>
          </Labelled>
        ) : (
          <Warning>{t('Add a site in Settings before creating a site specification.')}</Warning>
        )}
        <Labelled label={t('Grade')}>
          <TextInput value={grade} maxLength={40} onChange={(e) => setGrade(e.target.value)} className="num" />
        </Labelled>
        <div className="grid grid-cols-2 gap-3">
          <Labelled label={t('Cement (kg/m³)')}>
            <TextInput type="number" min={1} value={cement} onChange={(e) => setCement(e.target.value)} className="num" />
          </Labelled>
          <Labelled label={t('Curing (days)')}>
            <TextInput type="number" min={1} value={curingDays} onChange={(e) => setCuringDays(e.target.value)} className="num" />
          </Labelled>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Labelled label={t('Wastage min (%)')}>
            <TextInput type="number" min={0} max={100} value={wastageMin} onChange={(e) => setWastageMin(e.target.value)} className="num" />
          </Labelled>
          <Labelled label={t('Wastage max (%)')}>
            <TextInput type="number" min={0} max={100} value={wastageMax} onChange={(e) => setWastageMax(e.target.value)} className="num" />
          </Labelled>
        </div>
        {create.error && <Warning>{errorText(create.error)}</Warning>}
      </div>
    </Overlay>
  );
}
