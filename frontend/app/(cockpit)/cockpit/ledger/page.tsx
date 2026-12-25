'use client';

import { useInfiniteQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { useCockpit, useT } from '@/components/cockpit/context';
import { ReasonDialog } from '@/components/cockpit/ReasonDialog';
import { ReadOnlyBadge } from '@/components/cockpit/ReadOnlyBadge';
import { AsOf, Badge, Button, DataTable, ErrorState, PageTitle, Panel, Quantity, Select, SkeletonRows } from '@/components/cockpit/ui_compat';
import { apiRequest } from '@/lib/api/client';
import { useAction, useApi, useMe } from '@/lib/api/hooks';
import { POLL_INTERVAL_MS, useIsLive } from '@/lib/api/realtime';
import type { LedgerEvent, Page, SiteSummary } from '@/lib/api/types';
import { formatDateTime, humanise } from '@/lib/format';
import { canEdit, isReadOnly } from '@/lib/rbac';

const TOPICS = ['ledger', 'stock', 'overview', 'audit'];

export default function LedgerPage() {
  const { t, locale } = useT();
  const { notify } = useCockpit();
  const me = useMe().data;
  const editable = canEdit(me?.role, 'ledger');
  const readOnly = isReadOnly(me?.role, 'ledger');
  const live = useIsLive();
  const [siteId, setSiteId] = useState('');
  const [target, setTarget] = useState<LedgerEvent | null>(null);
  const reverse = useAction(TOPICS);
  const sites = useApi<SiteSummary[] | { items: SiteSummary[] }>('sites', '/sites', { staleTime: 60_000 });
  const siteRows = Array.isArray(sites.data) ? sites.data : sites.data?.items ?? [];
  const query = useInfiniteQuery({
    queryKey: ['ledger', siteId, me?.id, me?.role],
    queryFn: ({ pageParam, signal }) => {
      const search = new URLSearchParams();
      if (siteId) search.set('site_id', siteId);
      if (pageParam) search.set('cursor', pageParam);
      return apiRequest<Page<LedgerEvent>>(`/ledger?${search}`, { signal });
    },
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    enabled: me !== undefined,
    refetchInterval: live ? false : POLL_INTERVAL_MS,
  });
  const events = query.data?.pages.flatMap((page) => page.items) ?? [];

  return (
    <>
      <PageTitle title={t('Ledger')} actions={
        <Select aria-label={t('Site')} value={siteId} onChange={(event) => setSiteId(event.target.value)} className="w-52!"><option value="">{t('All sites')}</option>{siteRows.map((site) => <option key={site.id} value={site.id}>{site.name}</option>)}</Select>
      }>{t('Entries are never edited or deleted. A mistake is corrected by a reversing entry.')}</PageTitle>
      <Panel title={t('Events')} height={640} action={readOnly ? <ReadOnlyBadge /> : undefined}>
        {query.data ? (
          <>
            <DataTable<LedgerEvent> caption={t('Events')} rows={events} rowKey={(row) => row.id} empty={t('No entries yet.')} columns={[
              { key: 'seq', header: '#', render: (row) => <span className="num opacity-85">{row.sequence}</span> },
              { key: 'at', header: t('When'), render: (row) => <span className="num text-[13px]">{formatDateTime(row.occurred_at, locale)}</span> },
              { key: 'what', header: t('Entry'), render: (row) => <span className="block max-w-md whitespace-normal">{row.description}<span className="block text-xs opacity-80">{humanise(row.event_type)}</span></span> },
              { key: 'qty', header: t('Quantity'), numeric: true, render: (row) => <Quantity value={row.quantity} unit={row.unit} /> },
              { key: 'site', header: t('Site'), render: (row) => row.site_name ?? '–' },
              { key: 'by', header: t('By'), render: (row) => <span>{row.actor}<span className="block text-xs opacity-80">{humanise(row.source)}</span></span> },
              { key: 'action', header: t('Action'), render: (row) => row.reversed_by_id ? <Badge>{t('Reversed')}</Badge> : row.reverses_id ? <Badge>{t('Reversing entry')}</Badge> : editable ? <Button small onClick={() => { reverse.reset(); setTarget(row); }}>{t('Reverse')}</Button> : <span className="text-xs opacity-60">–</span> },
            ]} />
            <div className="mt-3 flex items-center justify-between"><AsOf at={query.data.pages[0]?.as_of} />{query.hasNextPage && <Button small pending={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>{t('Show older')}</Button>}</div>
          </>
        ) : query.isError ? <ErrorState error={query.error} onRetry={() => void query.refetch()} /> : <SkeletonRows />}
      </Panel>
      {target && (
        <ReasonDialog title={t('Reverse entry {n}', { n: target.sequence })} confirmLabel={t('Add reversing entry')} pending={reverse.isPending} error={reverse.error} onClose={() => setTarget(null)}
          onConfirm={(reason) => reverse.mutate({ path: `/ledger/${encodeURIComponent(target.id)}/reverse`, body: { reason, expected_version: target.version } }, { onSuccess: () => { setTarget(null); notify('ok', t('Reversing entry added.')); } })}>
          <p>{target.description}</p><p className="opacity-85">{t('The original stays in the ledger, marked as reversed.')}</p>
        </ReasonDialog>
      )}
    </>
  );
}
