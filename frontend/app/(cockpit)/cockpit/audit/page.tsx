'use client';

import { useInfiniteQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { AuditDiffView } from '@/components/cockpit/AuditDiffView';
import { useT } from '@/components/cockpit/context';
import { ReadOnlyBadge } from '@/components/cockpit/ReadOnlyBadge';
import { AsOf, Badge, Button, Empty, ErrorState, Labelled, PageTitle, Panel, SkeletonRows, TextInput } from '@/components/cockpit/ui_compat';
import { apiRequest } from '@/lib/api/client';
import { useMe } from '@/lib/api/hooks';
import { POLL_INTERVAL_MS, useIsLive } from '@/lib/api/realtime';
import type { ChangeEvent, Page } from '@/lib/api/types';
import { formatDateTime, humanise } from '@/lib/format';
import { useDebounced } from '@/lib/useDebounced';

const EMPTY = { actor: '', entity: '', from: '', to: '' };

export default function AuditPage() {
  const { t, locale } = useT();
  const me = useMe().data;
  const live = useIsLive();
  const [filters, setFilters] = useState(EMPTY);
  const applied = useDebounced(filters, 300);
  const query = useInfiniteQuery({
    queryKey: ['audit', applied, me?.id, me?.role],
    queryFn: ({ pageParam, signal }) => {
      const search = new URLSearchParams(Object.entries(applied).filter(([, value]) => value !== ''));
      if (pageParam) search.set('cursor', pageParam);
      return apiRequest<Page<ChangeEvent>>(`/audit?${search}`, { signal });
    },
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    enabled: me !== undefined,
    refetchInterval: live ? false : POLL_INTERVAL_MS,
  });
  const events = query.data?.pages.flatMap((page) => page.items) ?? [];
  const field = (key: keyof typeof EMPTY) => ({ value: filters[key], onChange: (event: { target: { value: string } }) => setFilters((current) => ({ ...current, [key]: event.target.value })) });

  return (
    <>
      <PageTitle title={t('Audit')}>{t('Who changed what, when and why.')}</PageTitle>
      <div className="mb-3 grid items-end gap-3 rounded-[20px] border border-(--line) bg-(--bezel) p-4 sm:grid-cols-2 xl:grid-cols-[1fr_1fr_170px_170px_auto]">
        <Labelled label={t('Person')}><TextInput type="search" {...field('actor')} /></Labelled>
        <Labelled label={t('Record')}><TextInput type="search" {...field('entity')} /></Labelled>
        <Labelled label={t('From date')}><TextInput type="date" max={filters.to || undefined} {...field('from')} /></Labelled>
        <Labelled label={t('To date')}><TextInput type="date" min={filters.from || undefined} {...field('to')} /></Labelled>
        <Button disabled={Object.values(filters).every((value) => value === '')} onClick={() => setFilters(EMPTY)}>{t('Clear')}</Button>
      </div>
      <Panel title={t('Changes')} height={620} action={<ReadOnlyBadge />}>
        {query.data ? events.length === 0 ? <Empty>{t('No changes match.')}</Empty> : (
          <>
            <ul className="divide-y divide-white/12">
              {events.map((event) => (
                <li key={event.id}>
                  <details>
                    <summary className="flex flex-wrap items-center gap-x-4 gap-y-1 py-3 text-sm">
                      <time className="num w-32 text-[13px] opacity-85">{formatDateTime(event.at, locale)}</time>
                      <span className="font-medium">{event.actor}</span><Badge>{humanise(event.action)}</Badge>
                      <span>{humanise(event.entity_type)}: {event.entity_label}</span>
                      <span className="ml-auto text-xs opacity-85">{t('{n} fields', { n: event.changes.length })}</span>
                    </summary>
                    <div className="mb-3 rounded-2xl bg-white/6 p-4">{event.reason && <p className="mb-2 text-sm">{t('Reason')}: {event.reason}</p>}<AuditDiffView changes={event.changes} /></div>
                  </details>
                </li>
              ))}
            </ul>
            <div className="mt-3 flex items-center justify-between"><AsOf at={query.data.pages[0]?.as_of} />{query.hasNextPage && <Button small pending={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>{t('Show older')}</Button>}</div>
          </>
        ) : query.isError ? <ErrorState error={query.error} onRetry={() => void query.refetch()} /> : <SkeletonRows />}
      </Panel>
    </>
  );
}
