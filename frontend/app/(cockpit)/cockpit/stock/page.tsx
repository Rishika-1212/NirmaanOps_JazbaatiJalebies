'use client';

import { ArrowLeftRight } from 'lucide-react';
import { useState } from 'react';
import { useCockpit, useErrorText, useT } from '@/components/cockpit/context';
import { ReadOnlyBadge } from '@/components/cockpit/ReadOnlyBadge';
import { AsOf, Button, DataTable, Labelled, Loaded, Overlay, PageTitle, Panel, Quantity, Select, TextInput, Warning } from '@/components/cockpit/ui_compat';
import { useAction, useApi, useMe } from '@/lib/api/hooks';
import type { SiteSummary, StockRow } from '@/lib/api/types';
import { formatNumber } from '@/lib/format';
import { canEdit, isReadOnly } from '@/lib/rbac';

const TOPICS = ['stock', 'sites', 'ledger', 'overview'];

export default function StockPage() {
  const { t } = useT();
  const role = useMe().data?.role;
  const editable = canEdit(role, 'stock');
  const readOnly = isReadOnly(role, 'stock');
  const [siteId, setSiteId] = useState('');
  const [moving, setMoving] = useState<StockRow | null>(null);
  const sites = useApi<SiteSummary[] | { items: SiteSummary[] }>('sites', '/sites', { staleTime: 60_000 });
  const siteRows = Array.isArray(sites.data) ? sites.data : sites.data?.items ?? [];
  const query = useApi<StockRow[]>('stock', siteId ? `/stock?site_id=${encodeURIComponent(siteId)}` : '/stock');
  return (
    <>
      <PageTitle title={t('Materials')} actions={
        <Select aria-label={t('Site')} value={siteId} onChange={(event) => setSiteId(event.target.value)} className="w-52!">
          <option value="">{t('All sites')}</option>
          {siteRows.map((site) => <option key={site.id} value={site.id}>{site.name}</option>)}
        </Select>
      }>{t('Book is what the entries add up to. Verified is what someone last counted.')}</PageTitle>
      <Panel title={t('Stock')} height={620} action={readOnly ? <ReadOnlyBadge /> : undefined}>
        <Loaded query={query}>
          {(rows) => <DataTable<StockRow> caption={t('Stock')} rows={rows} rowKey={(row) => row.id} empty={t('No stock is recorded.')} columns={[
            { key: 'material', header: t('Material'), render: (row) => <span className="font-medium">{row.material_name}</span> },
            { key: 'site', header: t('Site'), render: (row) => row.site_name },
            { key: 'book', header: t('Book'), numeric: true, render: (row) => <><Quantity value={row.book} unit={row.unit} /><AsOf at={row.as_of} className="block" /></> },
            { key: 'verified', header: t('Verified'), numeric: true, render: (row) => <><Quantity value={row.verified} unit={row.unit} /><AsOf at={row.verified_at} className="block" /></> },
            { key: 'gap', header: t('Difference'), numeric: true, render: (row) => <Quantity value={row.book === null || row.verified === null ? null : row.verified - row.book} unit={row.unit} /> },
            { key: 'transit', header: t('In transit'), numeric: true, render: (row) => <Quantity value={row.in_transit} unit={row.unit} /> },
            ...(editable ? [{ key: 'action', header: t('Action'), render: (row: StockRow) => <Button small disabled={!row.book || row.book <= 0} onClick={() => setMoving(row)}><ArrowLeftRight size={14} />{t('Transfer')}</Button> }] : []),
          ]} />}
        </Loaded>
      </Panel>
      {editable && moving && <TransferModal row={moving} sites={siteRows.filter((site) => site.id !== moving.site_id)} onClose={() => setMoving(null)} />}
    </>
  );
}

function TransferModal({ row, sites, onClose }: { row: StockRow; sites: SiteSummary[]; onClose: () => void }) {
  const { t } = useT();
  const { notify } = useCockpit();
  const errorText = useErrorText();
  const transfer = useAction(TOPICS);
  const [to, setTo] = useState('');
  const [amount, setAmount] = useState('');
  const [note, setNote] = useState('');
  const quantity = Number(amount);
  const available = row.book ?? 0;
  const tooMuch = quantity > available;
  const ready = to !== '' && amount !== '' && Number.isFinite(quantity) && quantity > 0 && !tooMuch;
  const send = (): void => transfer.mutate({
    path: '/transfers',
    body: { from_site_id: row.site_id, to_site_id: to, material_id: row.material_id, quantity, unit: row.unit, note: note.trim() || null, expected_version: row.version },
  }, {
    onSuccess: () => {
      notify('ok', t('Transfer recorded. It stays in transit until the other site confirms.'));
      onClose();
    },
  });
  return (
    <Overlay kind="modal" title={t('Transfer {material}', { material: row.material_name })} onClose={onClose}
      footer={<><Button onClick={onClose}>{t('Cancel')}</Button><Button look="primary" disabled={!ready} pending={transfer.isPending} onClick={send}>{t('Record transfer')}</Button></>}>
      <div className="space-y-4">
        <p className="text-sm">{t('From {site}: {n} {unit} in the book.', { site: row.site_name, n: formatNumber(available), unit: row.unit })}</p>
        <Labelled label={t('To')}><Select value={to} onChange={(event) => setTo(event.target.value)}><option value="">{t('Choose a site')}</option>{sites.map((site) => <option key={site.id} value={site.id}>{site.name}</option>)}</Select></Labelled>
        <Labelled label={`${t('Quantity')} (${row.unit})`}><TextInput type="number" inputMode="decimal" min={0} max={available} step="any" value={amount} onChange={(event) => setAmount(event.target.value)} aria-invalid={tooMuch} /></Labelled>
        <Labelled label={t('Note')}><TextInput value={note} maxLength={200} onChange={(event) => setNote(event.target.value)} /></Labelled>
        {tooMuch && <Warning>{t('This is more than the book shows at this site.')}</Warning>}
        {transfer.error && <Warning>{errorText(transfer.error)}</Warning>}
      </div>
    </Overlay>
  );
}
