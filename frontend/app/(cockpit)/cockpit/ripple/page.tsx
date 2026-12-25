'use client';

import { Plus, Undo2, X } from 'lucide-react';
import { useState, type FormEvent, type ReactNode } from 'react';
import { useCockpit, useErrorText, useT } from '@/components/cockpit/context';
import { OPTION } from '@/components/cockpit/labels';
import { ReasonDialog } from '@/components/cockpit/ReasonDialog';
import { AsOf, Badge, Button, DataTable, Empty, IconButton, Labelled, Loaded, MathButton, Money, NotAvailable, Overlay, PageTitle, Panel, Segmented, Select, SkeletonRows, TextArea, TextInput, Warning } from '@/components/cockpit/ui_compat';
import { ApiError } from '@/lib/api/client';
import { useAction, useApi, useCanSeeMoney } from '@/lib/api/hooks';
import type { Primitive, PrimitiveSpec, PriorityMode, RippleCatalogue, RippleCommit, RippleOption, RippleOptionKey, RippleParse, RippleRun } from '@/lib/api/types';
import { formatDate, formatDateTime, formatNumber } from '@/lib/format';

const NONE: string[] = [];
const COMMIT_TOPICS = ['ripple', 'overview', 'cash', 'obligations', 'workforce', 'stock', 'sites', 'ledger', 'audit'];
const PRIORITIES: ReadonlyArray<{ value: PriorityMode; label: string }> = [
  { value: 'deadline', label: 'Deadline' }, { value: 'cash', label: 'Cash' }, { value: 'cost', label: 'Cost' },
];
const ORDER: readonly RippleOptionKey[] = ['AS_IS', 'REBALANCE', 'HOLD'];

export default function RipplePage() {
  const { t, locale } = useT();
  const { notify } = useCockpit();
  const errorText = useErrorText();
  const seesMoney = useCanSeeMoney();
  const catalogue = useApi<RippleCatalogue>('ripple', '/ripple/catalogue', { staleTime: 5 * 60_000 });
  const commits = useApi<RippleCommit[]>('ripple', '/ripple/commits');
  const [primitives, setPrimitives] = useState<Primitive[]>([]);
  const [priority, setPriority] = useState<PriorityMode>('deadline');
  const [text, setText] = useState('');
  const [notUnderstood, setNotUnderstood] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [chosen, setChosen] = useState<RippleOption | null>(null);
  const [undoing, setUndoing] = useState<RippleCommit | null>(null);
  const parse = useAction<RippleParse>(NONE);
  const simulate = useAction<RippleRun>(NONE);
  const commit = useAction(COMMIT_TOPICS);
  const rollback = useAction(COMMIT_TOPICS);
  const run = simulate.data;

  /** Any change to the question makes the old answer invalid, so it goes. */
  const change = (next: Primitive[] | ((current: Primitive[]) => Primitive[])): void => {
    setPrimitives(next);
    simulate.reset();
  };
  const runParse = (event: FormEvent): void => {
    event.preventDefault();
    if (!text.trim()) return;
    parse.mutate({ path: '/ripple/parse', body: { text: text.trim(), locale }, timeoutMs: 45_000 }, {
      onSuccess: (result) => {
        change((current) => [...current, ...result.primitives]);
        setNotUnderstood(result.not_understood);
        if (result.primitives.length > 0) setText('');
      },
    });
  };
  const confirm = (reason: string): void => {
    if (!run || !chosen) return;
    commit.mutate({ path: '/ripple/commits', body: { run_id: run.id, option_key: chosen.key, snapshot_hash: run.snapshot_hash, reason } }, {
      onSuccess: () => {
        setChosen(null);
        change([]);
        notify('ok', t('Plan committed. You can roll it back below.'));
      },
      onError: (error) => {
        // The site moved on since this was worked out: the figures are stale.
        if (error instanceof ApiError && error.status === 409) {
          setChosen(null);
          simulate.reset();
          notify('problem', t('The records changed after this was worked out. Run it again.'));
        }
      },
    });
  };
  const label = (primitive: Primitive): string => primitive.summary ?? catalogue.data?.primitives.find((item) => item.kind === primitive.kind)?.label ?? primitive.kind;

  return (
    <>
      <PageTitle title={t('Ripple Sim')} actions={<Segmented label={t('Priority Mode')} value={priority} onChange={(next) => { setPriority(next); simulate.reset(); }} options={PRIORITIES.filter((item) => seesMoney || item.value === 'deadline').map((item) => ({ ...item, label: t(item.label) }))} />}>
        {t('See what a change would do before it happens. Nothing is recorded until you commit.')}
      </PageTitle>

      <div className="grid gap-2.5 xl:grid-cols-2">
        <Panel title={t('What happened?')} tone="kpi" height={350}>
          <div className="min-h-10">
            {catalogue.data
              ? <div className="flex flex-wrap gap-2">{catalogue.data.presets.map((preset) => <Button key={preset.id} small look="light" onClick={() => change([...primitives, ...preset.primitives])}>{preset.label}</Button>)}</div>
              : catalogue.isError ? <p role="alert" className="text-sm">{errorText(catalogue.error)}</p> : <div className="h-10"><SkeletonRows /></div>}
          </div>
          <form onSubmit={runParse} className="mt-4">
            <Labelled label={t('Custom / NL Twist Box')}><TextArea value={text} maxLength={600} onChange={(event) => setText(event.target.value)} placeholder={t('Describe the change in your own words')} className="bg-obsidian/30" /></Labelled>
            <div className="mt-2 flex flex-wrap gap-2">
              <Button type="submit" look="dark" disabled={!text.trim()} pending={parse.isPending}>{t('Read this')}</Button>
              <Button disabled={!catalogue.data} onClick={() => setAdding(true)}><Plus size={15} />{t('Build it from parts')}</Button>
            </div>
          </form>
          {(parse.error || notUnderstood) && <p role="alert" className="mt-2 text-sm">{parse.error ? errorText(parse.error) : `${t('Not understood')}: ${notUnderstood}`}</p>}
        </Panel>
        <Panel title={t('Changes to test')} height={350}>
          <div className="flex h-full flex-col">
            <div className="min-h-0 flex-1 overflow-auto">
              {primitives.length === 0 ? <Empty>{t('Pick one, describe one, or build one. Several can be tested together.')}</Empty> : (
                <ul className="space-y-1.5 text-sm">
                  {primitives.map((primitive, index) => (
                    <li key={index} className="flex items-center justify-between gap-3 rounded-xl bg-white/8 py-1 pl-3 pr-1">
                      <span>{label(primitive)}</span>
                      <IconButton label={t('Remove')} onClick={() => change(primitives.filter((_, other) => other !== index))}><X size={16} /></IconButton>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            {simulate.error && <p role="alert" className="mt-2 text-sm text-amber">{errorText(simulate.error)}</p>}
            <div className="mt-3 flex justify-end gap-2">
              <Button disabled={primitives.length === 0} onClick={() => change([])}>{t('Clear')}</Button>
              <Button look="primary" disabled={primitives.length === 0} pending={simulate.isPending} onClick={() => simulate.mutate({ path: '/ripple/simulate', body: { primitives: primitives.map(({ kind, params }) => ({ kind, params })), priority }, timeoutMs: 60_000 })}>{t('Work it out')}</Button>
            </div>
          </div>
        </Panel>
      </div>

      <h2 className="mb-2 mt-5 flex flex-wrap items-baseline gap-3 text-lg font-normal">{t('Three ways to respond')}{run && <AsOf at={run.as_of} />}</h2>
      <div className="grid gap-2.5 lg:grid-cols-3">
        {ORDER.map((key) => {
          const option = run?.options.find((item) => item.key === key);
          return (
            <Panel key={key} title={t(OPTION[key])} height={400} className={option?.recommended ? 'ring-2 ring-(--accent)' : ''} action={option?.recommended ? <Badge>{t('Best fit for this priority')}</Badge> : undefined}>
              {simulate.isPending ? <SkeletonRows /> : !option ? <Empty>{run ? t('Not possible for this change.') : t('Run a change to see this.')}</Empty> : (
                <div className="flex h-full flex-col gap-3 text-sm">
                  <div><p className="font-medium">{option.title}</p>{option.summary && <p className="opacity-90">{option.summary}</p>}</div>
                  <dl className="space-y-1.5">
                    {seesMoney && <Line label={t('Net change')}><Money value={option.delta_net_inr} signed /><MathButton traceId={option.trace_id} /></Line>}
                    <Line label={t('Delay')}>{option.slip_days === null ? <NotAvailable /> : <span className="num">{formatNumber(option.slip_days)} <span className="font-sans">{t('days')}</span></span>}</Line>
                    {seesMoney && <Line label={t('First projected deficit')}>{formatDate(option.first_deficit_date, locale, true) ?? t('None in 14 days')}</Line>}
                  </dl>
                  <ul className="min-h-0 flex-1 list-disc space-y-1 overflow-auto pl-5">{option.actions.map((action, index) => <li key={index}>{action}</li>)}</ul>
                  <Button look="light" onClick={() => { commit.reset(); setChosen(option); }}>{t('Commit this plan')}</Button>
                </div>
              )}
            </Panel>
          );
        })}
      </div>

      <Panel title={t('Committed plans')} tone="paper" height={260} className="mt-2.5">
        <Loaded query={commits}>
          {(rows) => <DataTable<RippleCommit> caption={t('Committed plans')} rows={rows} rowKey={(row) => row.id} empty={t('No plans have been committed.')} columns={[
            { key: 'plan', header: t('Plan'), render: (row) => <span className="font-medium">{row.label}</span> },
            { key: 'option', header: t('Response'), render: (row) => t(OPTION[row.option_key]) },
            { key: 'at', header: t('When'), render: (row) => <span className="num text-[13px]">{formatDateTime(row.committed_at, locale)}</span> },
            { key: 'by', header: t('By'), render: (row) => row.actor },
            { key: 'action', header: t('Action'), render: (row) => row.rolled_back_at ? <Badge>{t('Rolled back')}</Badge> : <Button small disabled={!row.can_roll_back} onClick={() => { rollback.reset(); setUndoing(row); }}><Undo2 size={14} />{t('Roll back')}</Button> },
          ]} />}
        </Loaded>
      </Panel>

      {adding && catalogue.data && <PartDialog specs={catalogue.data.primitives} onClose={() => setAdding(false)} onAdd={(primitive) => { change([...primitives, primitive]); setAdding(false); }} />}
      {chosen && run && (
        <ReasonDialog title={`${t('Commit this plan')}: ${t(OPTION[chosen.key])}`} confirmLabel={t('Commit')} pending={commit.isPending} error={commit.error} onConfirm={confirm} onClose={() => setChosen(null)}>
          <ul className="list-disc space-y-1 pl-5">{chosen.actions.map((action, index) => <li key={index}>{action}</li>)}</ul>
          <p className="num break-all text-xs opacity-80">{t('Snapshot')} {run.snapshot_hash}</p>
        </ReasonDialog>
      )}
      {undoing && (
        <ReasonDialog title={t('Roll back {plan}', { plan: undoing.label })} confirmLabel={t('Roll back')} pending={rollback.isPending} error={rollback.error} onClose={() => setUndoing(null)}
          onConfirm={(reason) => rollback.mutate({ path: `/ripple/commits/${encodeURIComponent(undoing.id)}/rollback`, body: { reason, expected_version: undoing.version } }, { onSuccess: () => { setUndoing(null); notify('ok', t('Plan rolled back.')); } })} />
      )}
    </>
  );
}

function Line({ label, children }: { label: string; children: ReactNode }) {
  return <div className="flex items-center justify-between gap-3 border-b border-white/12 pb-1.5"><dt className="opacity-85">{label}</dt><dd className="flex items-center gap-1 text-base">{children}</dd></div>;
}

/** The form is drawn from the server's description of each building block. */
function PartDialog({ specs, onAdd, onClose }: { specs: PrimitiveSpec[]; onAdd: (primitive: Primitive) => void; onClose: () => void }) {
  const { t } = useT();
  const [kind, setKind] = useState(specs[0]?.kind ?? '');
  const [values, setValues] = useState<Record<string, string>>({});
  const spec = specs.find((item) => item.kind === kind);
  const valid = spec !== undefined && spec.params.every((param) => {
    const value = values[param.key] ?? '';
    if (value.trim() === '') return false;
    if (param.type !== 'number') return true;
    const number = Number(value);
    return Number.isFinite(number) && (param.min === null || number >= param.min) && (param.max === null || number <= param.max);
  });
  const add = (): void => {
    if (!spec) return;
    const params: Primitive['params'] = {};
    const shown: string[] = [];
    for (const param of spec.params) {
      const value = values[param.key] ?? '';
      params[param.key] = param.type === 'number' ? Number(value) : value;
      const text = param.options?.find((option) => option.value === value)?.label ?? value;
      shown.push(`${param.label} ${text}${param.unit ? ` ${param.unit}` : ''}`);
    }
    onAdd({ kind: spec.kind, params, summary: [spec.label, shown.join(', ')].filter(Boolean).join(': ') });
  };
  return (
    <Overlay kind="modal" title={t('Build it from parts')} onClose={onClose} footer={<><Button onClick={onClose}>{t('Cancel')}</Button><Button look="primary" disabled={!valid} onClick={add}>{t('Add')}</Button></>}>
      <div className="space-y-4">
        {specs.length === 0 && <Warning>{t('No building blocks are available.')}</Warning>}
        <Labelled label={t('Kind of change')}><Select value={kind} onChange={(event) => { setKind(event.target.value); setValues({}); }}>{specs.map((item) => <option key={item.kind} value={item.kind}>{item.label}</option>)}</Select></Labelled>
        {spec?.params.map((param) => {
          const common = { value: values[param.key] ?? '', onChange: (event: { target: { value: string } }) => setValues((current) => ({ ...current, [param.key]: event.target.value })) };
          return (
            <Labelled key={param.key} label={param.unit ? `${param.label} (${param.unit})` : param.label}>
              {param.type === 'choice'
                ? <Select {...common}><option value="">{t('Choose')}</option>{(param.options ?? []).map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</Select>
                : <TextInput {...common} type={param.type} {...(param.type === 'number' ? { step: 'any', ...(param.min === null ? {} : { min: param.min }), ...(param.max === null ? {} : { max: param.max }) } : {})} />}
            </Labelled>
          );
        })}
      </div>
    </Overlay>
  );
}
