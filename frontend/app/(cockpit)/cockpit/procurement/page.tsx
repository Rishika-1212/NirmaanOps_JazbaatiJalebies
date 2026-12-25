'use client';

import { useState } from 'react';
import { PriceChart } from '@/components/cockpit/charts';
import { ChartPanel } from '@/components/cockpit/charts/ChartPanel';
import { useCockpit, useErrorText, useT } from '@/components/cockpit/context';
import { HANDSHAKE } from '@/components/cockpit/labels';
import { Pill } from '@/components/cockpit/Pill';
import { ReadOnlyBadge } from '@/components/cockpit/ReadOnlyBadge';
import { AsOf, Badge, Button, DataTable, Empty, Labelled, Loaded, Money, NotAvailable, Overlay, PageTitle, Panel, Quantity, Segmented, Select, TextInput, Warning } from '@/components/cockpit/ui_compat';
import { useAction, useApi, useCanSeeMoney, useMe } from '@/lib/api/hooks';
import type { Handshake, PriceHistory, Procurement, ProcurementDoc, ThreeWayRow, VendorScore } from '@/lib/api/types';
import { formatDate, formatDateTime, formatNumber, humanise } from '@/lib/format';
import { canEdit, isReadOnly } from '@/lib/rbac';

const TOPICS = ['procurement', 'stock', 'ledger', 'cases'];
const DOCS = ['orders', 'receipts', 'bills'] as const;
const DOC_LABEL = { orders: 'Purchase orders', receipts: 'Receipts', bills: 'Bills' } as const;
const FLAG = { POSSIBLE_DUPLICATE: 'Possible duplicate', POSSIBLE_SPLIT: 'Possible split order' } as const;
/** Fewer deliveries than this say nothing about a vendor. */
const MIN_DELIVERIES = 5;

export default function ProcurementPage() {
  const { t, locale } = useT();
  const seesMoney = useCanSeeMoney();
  const role = useMe().data?.role;
  const editable = canEdit(role, 'procurement');
  const readOnly = isReadOnly(role, 'procurement');
  const [kind, setKind] = useState<(typeof DOCS)[number]>('orders');
  const [handshake, setHandshake] = useState<ThreeWayRow | null>(null);
  const query = useApi<Procurement>('procurement', '/procurement');
  const live = handshake ? (query.data?.compare.find((row) => row.id === handshake.id) ?? handshake) : null;

  return (
    <>
      <PageTitle title={t('Procurement')}>{t('Ordered, received and billed, compared line by line.')}</PageTitle>
      <Panel title={t('Order, receipt and bill')} height={340} action={readOnly ? <ReadOnlyBadge /> : undefined}>
        <Loaded query={query}>
          {(data) => (
            <>
              <DataTable<ThreeWayRow> caption={t('Order, receipt and bill')} rows={data.compare} rowKey={(row) => row.id} empty={t('Nothing to compare yet.')} columns={[
                { key: 'material', header: t('Material'), render: (row) => <span className="font-medium">{row.material_name}</span> },
                { key: 'ordered', header: t('Ordered'), numeric: true, render: (row) => <DocQuantity value={row.ordered} unit={row.unit} reference={row.po_ref} /> },
                { key: 'received', header: t('Received'), numeric: true, render: (row) => <DocQuantity value={row.received} unit={row.unit} reference={row.receipt_ref} /> },
                { key: 'billed', header: t('Billed'), numeric: true, render: (row) => <DocQuantity value={row.billed} unit={row.unit} reference={row.bill_ref} /> },
                { key: 'note', header: t('Comparison'), render: (row) => <span className="block max-w-64 whitespace-normal"><Comparison row={row} />{row.note && <span className="block text-xs opacity-85">{row.note}</span>}</span> },
                { key: 'handshake', header: t('Handover'), render: (row) => <span className="flex items-center gap-2"><Pill of={HANDSHAKE[row.handshake_state]} />{editable && row.receipt_id && row.handshake_state !== 'COMPLETE' && <Button small onClick={() => setHandshake(row)}>{t(row.handshake_state === 'NOT_STARTED' ? 'Start' : 'Enter code')}</Button>}</span> },
              ]} />
              <AsOf at={data.as_of} className="mt-2 block" />
            </>
          )}
        </Loaded>
      </Panel>

      <Panel title={t('Documents')} height={340} className="mt-2.5" action={<Segmented label={t('Documents')} value={kind} onChange={setKind} options={DOCS.map((value) => ({ value, label: t(DOC_LABEL[value]) }))} />}>
        <Loaded query={query}>
          {(data) => <DataTable<ProcurementDoc> caption={t(DOC_LABEL[kind])} rows={data[kind]} rowKey={(row) => row.id} empty={t('No documents yet.')} columns={[
            { key: 'ref', header: t('Reference'), render: (row) => <span className="num">{row.ref}</span> },
            { key: 'vendor', header: t('Vendor'), render: (row) => row.vendor_name },
            { key: 'material', header: t('Material'), render: (row) => row.material_name ?? <NotAvailable /> },
            { key: 'quantity', header: t('Quantity'), numeric: true, render: (row) => <Quantity value={row.quantity} unit={row.unit} /> },
            ...(seesMoney ? [{ key: 'amount', header: t('Amount'), numeric: true, render: (row: ProcurementDoc) => <Money value={row.amount_inr} /> }] : []),
            { key: 'date', header: t('Date'), render: (row) => formatDate(row.date, locale) ?? <NotAvailable /> },
            { key: 'status', header: t('Status'), render: (row) => humanise(row.status) },
            { key: 'flags', header: t('Check'), render: (row) => row.flags.length === 0 ? '–' : <ul className="max-w-72 space-y-1 whitespace-normal">{row.flags.map((flag) => <li key={flag.kind}><Badge>{t(FLAG[flag.kind])}</Badge> <span className="text-xs opacity-85">{flag.explanation}</span></li>)}</ul> },
          ]} />}
        </Loaded>
      </Panel>

      <div className="mt-2.5 grid gap-2.5 xl:grid-cols-2">
        {seesMoney && <PriceHistoryPanel materials={query.data?.materials ?? []} />}
        <Panel title={t('Vendor reliability')} height={360}>
          <Loaded query={query}>
            {(data) => <DataTable<VendorScore> caption={t('Vendor reliability')} rows={data.vendors} rowKey={(row) => row.id} empty={t('No vendors yet.')} columns={[
              { key: 'name', header: t('Vendor'), render: (row) => row.name },
              { key: 'deliveries', header: t('Deliveries'), numeric: true, render: (row) => <span className="num">{row.deliveries}</span> },
              { key: 'time', header: t('On time'), numeric: true, render: (row) => <Share row={row} value={row.on_time_percent} /> },
              { key: 'full', header: t('Full quantity'), numeric: true, render: (row) => <Share row={row} value={row.full_quantity_percent} /> },
            ]} />}
          </Loaded>
        </Panel>
      </div>
      {live && <HandshakeModal row={live} onClose={() => setHandshake(null)} />}
    </>
  );
}

function DocQuantity({ value, unit, reference }: { value: number | null; unit: string; reference: string | null }) {
  return <><Quantity value={value} unit={unit} />{reference && <span className="num block text-xs opacity-80">{reference}</span>}</>;
}

function Comparison({ row }: { row: ThreeWayRow }) {
  const { t } = useT();
  const known = [row.ordered, row.received, row.billed].filter((value) => value !== null);
  if (known.length < 3) return <Badge>{t('Documents missing')}</Badge>;
  return known.every((value) => value === known[0]) ? <Badge>{t('All three agree')}</Badge> : <Badge>{t('Quantities differ')}</Badge>;
}

function Share({ row, value }: { row: VendorScore; value: number | null }) {
  const { t } = useT();
  if (row.deliveries < MIN_DELIVERIES) return <span className="text-[13px] opacity-85">{t('not enough history')}</span>;
  return value === null ? <NotAvailable /> : <span className="num">{formatNumber(value)}%</span>;
}

function PriceHistoryPanel({ materials }: { materials: Procurement['materials'] }) {
  const { t, locale } = useT();
  const [chosen, setChosen] = useState('');
  const materialId = chosen || materials[0]?.id || null;
  const query = useApi<PriceHistory>('procurement', materialId ? `/procurement/price-history?material_id=${encodeURIComponent(materialId)}` : null);
  const nothing = <Empty>{t('No purchases are recorded for this material.')}</Empty>;
  if (!materialId) return <Panel title={t('Price history')} height={360}>{nothing}</Panel>;
  return (
    <ChartPanel title={t('Price history')} height={360} asOf={query.data?.as_of}
      action={<Select aria-label={t('Material')} value={materialId} onChange={(event) => setChosen(event.target.value)} className="min-h-8! w-40!">{materials.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</Select>}
      chart={<Loaded query={query}>{(data) => data.points.length === 0 ? nothing : <PriceChart history={data} />}</Loaded>}
      table={<Loaded query={query}>{(data) => <DataTable caption={t('Price history')} rows={data.points} rowKey={(row) => `${row.date}-${row.vendor_name}`} empty={t('No purchases are recorded for this material.')} columns={[
        { key: 'date', header: t('Date'), render: (row) => formatDate(row.date, locale) },
        { key: 'vendor', header: t('Vendor'), render: (row) => row.vendor_name },
        { key: 'price', header: `${t('Price')} / ${data.unit}`, numeric: true, render: (row) => <Money value={row.price_inr} /> },
      ]} />}</Loaded>}
    />
  );
}

/** Giver and receiver each type the code sent to their own phone. */
function HandshakeModal({ row, onClose }: { row: ThreeWayRow; onClose: () => void }) {
  const { t, locale } = useT();
  const { notify } = useCockpit();
  const errorText = useErrorText();
  const start = useAction<Handshake>(TOPICS);
  const verify = useAction<Handshake>(TOPICS);
  const [code, setCode] = useState('');
  const handshakeId = row.handshake_id ?? start.data?.id ?? null;
  const query = useApi<Handshake>('procurement', handshakeId ? `/procurement/handshakes/${encodeURIComponent(handshakeId)}` : null);
  const current = query.data ?? start.data;
  const party = current?.state === 'WAITING_RECEIVER' ? 'RECEIVER' : 'GIVER';
  const problem = start.error ?? verify.error;

  const submit = (): void => {
    if (!current) return;
    verify.mutate({ path: `/procurement/handshakes/${encodeURIComponent(current.id)}/verify`, body: { party, otp: code } }, {
      onSuccess: (next) => {
        setCode('');
        if (next.state === 'COMPLETE') {
          notify('ok', t('Both sides have confirmed the handover.'));
          onClose();
        }
      },
      onError: () => setCode(''),
    });
  };

  return (
    <Overlay kind="modal" title={t('Confirm handover')} onClose={onClose}
      footer={current
        ? <Button look="primary" disabled={!/^\d{4,8}$/.test(code)} pending={verify.isPending} onClick={submit}>{t('Confirm')}</Button>
        : <Button look="primary" pending={start.isPending} disabled={handshakeId !== null} onClick={() => start.mutate({ path: '/procurement/handshakes', body: { receipt_id: row.receipt_id } })}>{t('Send both codes')}</Button>}>
      <div className="min-h-44 space-y-4 text-sm">
        <p><span className="font-medium">{row.material_name}</span>: <Quantity value={row.received} unit={row.unit} /></p>
        {!current && <p>{t('The person giving and the person receiving each get their own code. The handover counts only after both are entered.')}</p>}
        {current && (
          <>
            <ol className="grid grid-cols-2 gap-2">
              <li className="rounded-xl bg-current/6 p-3"><span className="text-xs opacity-85">1. {t('Giver')}</span><br />{current.giver_name}<br />{t(current.state === 'WAITING_GIVER' ? 'Waiting for code' : 'Confirmed')}</li>
              <li className="rounded-xl bg-current/6 p-3"><span className="text-xs opacity-85">2. {t('Receiver')}</span><br />{current.receiver_name}<br />{t(current.state === 'COMPLETE' ? 'Confirmed' : 'Waiting for code')}</li>
            </ol>
            <Labelled label={t('Code from {name}', { name: party === 'GIVER' ? current.giver_name : current.receiver_name })} hint={current.expires_at ? t('Valid until {time}', { time: formatDateTime(current.expires_at, locale) ?? '' }) : ''}>
              <TextInput inputMode="numeric" autoComplete="one-time-code" maxLength={8} value={code} onChange={(event) => setCode(event.target.value.replace(/\D/g, ''))} className="num text-center text-xl tracking-[0.4em]" />
            </Labelled>
          </>
        )}
        {problem && <Warning>{errorText(problem)}</Warning>}
      </div>
    </Overlay>
  );
}
