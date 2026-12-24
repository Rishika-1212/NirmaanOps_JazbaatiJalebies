'use client';

import { CheckCircle2, CircleAlert, Download } from 'lucide-react';
import { useState, type ChangeEvent } from 'react';
import { useCockpit, useErrorText, useT } from '@/components/cockpit/context';
import { AsOf, Button, DataTable, Empty, Loaded, MoneyGate, PageTitle, Panel, Select, StatusPill, Warning } from '@/components/cockpit/ui_compat';
import { safeHref } from '@/lib/api/client';
import { useAction, useApi } from '@/lib/api/hooks';
import type { TallyExport, TallyMapping, TallyPreflight, TallyResponse } from '@/lib/api/types';

const TOPICS = ['tally'];
const NONE: string[] = [];
const EXPORT_POLL_MS = 2_000;
const EXPORT_STATE = { QUEUED: 'Waiting to start', BUILDING: 'Preparing the file', READY: 'Ready', FAILED: 'Not completed' } as const;

export default function TallyPage() {
  const { t } = useT();
  return (
    <MoneyGate>
      <PageTitle title={t('Tally')}>{t('Check, map, download, then load the answer Tally gives back.')}</PageTitle>
      <div className="grid gap-2.5 xl:grid-cols-2"><Preflight /><Mapping /><ExportPanel /><ResponsePanel /></div>
    </MoneyGate>
  );
}

function usePreflight() {
  return useApi<TallyPreflight>('tally', '/tally/preflight');
}

function Preflight() {
  const { t } = useT();
  const query = usePreflight();
  return (
    <Panel title={`1. ${t('Pre-flight')}`} height={400}>
      <Loaded query={query}>
        {(data) => (
          <>
            <ul className="space-y-2.5 text-sm">
              {data.checks.map((check) => (
                <li key={check.id} className="flex gap-3">{check.ok ? <CheckCircle2 size={19} className="shrink-0 text-emerald" /> : <CircleAlert size={19} className="shrink-0 text-amber" />}<div>{check.label}<span className="sr-only">: {t(check.ok ? 'Pass' : 'Needs attention')}</span>{check.detail && <p className="opacity-85">{check.detail}</p>}</div></li>
              ))}
            </ul>
            <AsOf at={data.as_of} className="mt-3 block" />
          </>
        )}
      </Loaded>
    </Panel>
  );
}

function ExportPanel() {
  const { t } = useT();
  const errorText = useErrorText();
  const preflight = usePreflight();
  const start = useAction<TallyExport>(NONE);
  const id = start.data?.id ?? null;
  const [finished, setFinished] = useState(false);
  const job = useApi<TallyExport>('tally_export', id ? `/tally/exports/${encodeURIComponent(id)}` : null, { pollMs: finished ? false : EXPORT_POLL_MS });
  const current = id ? (job.data?.id === id ? job.data : start.data) : undefined;
  const done = current?.state === 'READY' || current?.state === 'FAILED';
  if (done !== finished) setFinished(done);
  const href = safeHref(current?.download_url);
  return (
    <Panel title={`3. ${t('XML for Tally')}`} height={330}>
      <div className="flex h-full flex-col items-start gap-4 text-sm">
        <p>{t('The file is prepared in the background. You can keep working.')}</p>
        <Button look="light" disabled={!preflight.data?.ready || (id !== null && !done)} pending={start.isPending} onClick={() => start.mutate({ path: '/tally/exports' })}>{t('Prepare XML')}</Button>
        {preflight.data && !preflight.data.ready && <p className="text-amber">{t('Finish the pre-flight checks first.')}</p>}
        {start.error && <Warning>{errorText(start.error)}</Warning>}
        {current && (
          <div role="status" className="w-full space-y-3 rounded-2xl bg-white/8 p-4">
            <p className="flex items-center justify-between gap-3"><StatusPill tone={current.state === 'READY' ? 'good' : current.state === 'FAILED' ? 'bad' : 'warn'}>{t(EXPORT_STATE[current.state])}</StatusPill>{current.voucher_count !== null && <span>{t('{n} vouchers', { n: current.voucher_count })}</span>}</p>
            {current.error && <p>{current.error}</p>}
            {current.state === 'READY' && href && <a href={href} download className="inline-flex min-h-10 items-center gap-2 rounded-full bg-(--accent) px-4 font-medium"><Download size={16} />{t('Download XML')}</a>}
          </div>
        )}
      </div>
    </Panel>
  );
}

function Mapping() {
  const { t } = useT();
  const query = useApi<TallyMapping>('tally', '/tally/ledger-map');
  return <Panel title={`2. ${t('Ledger map')}`} height={400}><Loaded query={query}>{(map) => <MappingForm key={map.version} map={map} />}</Loaded></Panel>;
}

function MappingForm({ map }: { map: TallyMapping }) {
  const { t } = useT();
  const { notify } = useCockpit();
  const errorText = useErrorText();
  const save = useAction(TOPICS);
  const [changes, setChanges] = useState<Record<string, string>>({});
  const dirty = Object.keys(changes).length > 0;
  return (
    <div className="flex h-full flex-col gap-3">
      <div className="min-h-0 flex-1 overflow-auto">
        <DataTable caption={t('Ledger map')} rows={map.rows} rowKey={(row) => row.key} empty={t('Nothing needs mapping.')} columns={[
          { key: 'source', header: t('In NirmaanOps'), render: (row) => row.source_label },
          { key: 'ledger', header: t('Ledger in Tally'), render: (row) => (
            <Select aria-label={t('Ledger in Tally for {name}', { name: row.source_label })} value={changes[row.key] ?? row.tally_ledger ?? ''} onChange={(event) => setChanges((current) => ({ ...current, [row.key]: event.target.value }))} className="min-w-52">
              <option value="">{t('Not mapped')}</option>{map.ledgers.map((ledger) => <option key={ledger}>{ledger}</option>)}
            </Select>
          ) },
        ]} />
      </div>
      <div className="flex items-center justify-between gap-3"><AsOf at={map.as_of} />
        <Button look="light" disabled={!dirty} pending={save.isPending} onClick={() => save.mutate({ path: '/tally/ledger-map', method: 'PUT', body: { expected_version: map.version, mappings: Object.entries(changes).map(([key, ledger]) => ({ key, tally_ledger: ledger || null })) } }, { onSuccess: () => { setChanges({}); notify('ok', t('Ledger map saved.')); }, onError: (error) => notify('problem', errorText(error)) })}>{t('Save')}</Button>
      </div>
    </div>
  );
}

function ResponsePanel() {
  const { t } = useT();
  const errorText = useErrorText();
  const parse = useAction<TallyResponse>(TOPICS);
  const choose = (event: ChangeEvent<HTMLInputElement>): void => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    const body = new FormData();
    body.set('file', file);
    parse.mutate({ path: '/tally/responses', body, timeoutMs: 60_000 });
  };
  return (
    <Panel title={`4. ${t('Answer from Tally')}`} height={330}>
      <div className="space-y-4 text-sm">
        <p>{t('Load the response file Tally wrote after the import.')}</p>
        <label className="inline-flex min-h-10 cursor-pointer items-center rounded-full bg-white px-4 font-medium text-obsidian focus-within:outline-2">{parse.isPending ? t('Reading…') : t('Choose response file')}<input type="file" accept=".xml,.txt,text/xml,application/xml" disabled={parse.isPending} onChange={choose} className="sr-only" /></label>
        {parse.error && <Warning>{errorText(parse.error)}</Warning>}
        {parse.data && (
          <div role="status" className="space-y-3">
            <dl className="grid grid-cols-3 gap-2">{([['Created', parse.data.created], ['Altered', parse.data.altered], ['Ignored', parse.data.ignored]] as const).map(([label, value]) => <div key={label} className="rounded-2xl bg-white/8 p-3"><dt className="text-xs opacity-85">{t(label)}</dt><dd className="num text-2xl">{value}</dd></div>)}</dl>
            {parse.data.errors.length === 0 ? <Empty>{t('Tally reported no errors.')}</Empty> : <ul className="divide-y divide-white/12">{parse.data.errors.map((item, index) => <li key={index} className="py-2"><span className="num">{item.voucher_ref ?? '–'}</span> {item.message}</li>)}</ul>}
          </div>
        )}
      </div>
    </Panel>
  );
}
