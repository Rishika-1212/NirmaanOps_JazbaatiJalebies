'use client';

import type { UseQueryResult } from '@tanstack/react-query';
import { useState } from 'react';
import { CapacityPanel } from '@/components/cockpit/charts/panels';
import { useCockpit, useT } from '@/components/cockpit/context';
import { INTERLOCK } from '@/components/cockpit/labels';
import { Pill } from '@/components/cockpit/Pill';
import { Button, DataTable, Figure, Loaded, NotAvailable, PageTitle, Panel, Segmented } from '@/components/cockpit/ui_compat';
import { safeHref } from '@/lib/api/client';
import { useApi } from '@/lib/api/hooks';
import type { VoiceFeed, VoiceLogRow } from '@/lib/api/types';
import { formatDateTime, formatNumber } from '@/lib/format';

const WINDOWS = ['all', 'daily', 'weekly', 'monthly'] as const;
const LABEL = { all: 'All', daily: 'Daily', weekly: 'Weekly', monthly: 'Monthly' } as const;

export default function VoiceFeedPage() {
  const { t, locale } = useT();
  const { open } = useCockpit();
  const [range, setRange] = useState<(typeof WINDOWS)[number]>('all');
  const query = useApi<VoiceFeed>('voice', `/voice/feed?window=${range}`);
  return (
    <>
      <PageTitle title={t('Voice Feed')} actions={<Button look="dark" onClick={() => open({ kind: 'help', voice: true })}>{t('Ask by voice')}</Button>}>{t('What was said on site, and what it became.')}</PageTitle>
      <div className="grid gap-2.5 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <div className="grid gap-2.5 sm:grid-cols-2">
          <Tile query={query} title={t('Logs today')} pick={(data) => data.logs_today} />
          <Tile query={query} title={t('Sites reporting')} pick={(data) => data.sites_reporting} />
          <Tile query={query} title={t('Matched automatically')} pick={(data) => data.auto_matched} />
          <Tile query={query} title={t('Pending action')} pick={(data) => data.pending_action} />
        </div>
        <CapacityPanel query={query} pick={(data) => data.match_by_site} title={t('Voice match by site')} height={310} />
      </div>
      <Panel title={t('Live voice log')} height={460} className="mt-2.5" action={<Segmented label={t('Period')} value={range} onChange={setRange} options={WINDOWS.map((value) => ({ value, label: t(LABEL[value]) }))} />}>
        <Loaded query={query}>
          {(data) => <DataTable<VoiceLogRow> caption={t('Live voice log')} rows={data.rows} rowKey={(row) => row.id} empty={t('Nothing has been said in this period.')} columns={[
            { key: 'who', header: t('Worker / site'), render: (row) => <span>{row.speaker_name}<span className="block text-xs opacity-80">{row.site_name}</span></span> },
            { key: 'at', header: t('When'), render: (row) => <span className="num text-[13px]">{formatDateTime(row.at, locale)}</span> },
            { key: 'audio', header: t('Audio / transcript'), render: (row) => <Spoken row={row} /> },
            { key: 'action', header: t('Extracted action'), render: (row) => <span className="block max-w-64 whitespace-normal">{row.extracted_action ?? <NotAvailable />}</span> },
            { key: 'confidence', header: t('Confidence'), numeric: true, render: (row) => row.confidence_percent === null ? <NotAvailable /> : <span className="num">{formatNumber(row.confidence_percent)}%</span> },
            { key: 'state', header: t('Interlock state'), render: (row) => <Pill of={INTERLOCK[row.interlock_state]} /> },
          ]} />}
        </Loaded>
      </Panel>
    </>
  );
}

function Spoken({ row }: { row: VoiceLogRow }) {
  const audio = safeHref(row.audio_url);
  return (
    <div className="max-w-80 whitespace-normal">
      {audio && <audio controls preload="none" src={audio} className="mb-1 h-8 w-56" />}
      {row.transcript ? <p>“{row.transcript}”</p> : <NotAvailable />}
      {row.transcript_translation && <p className="text-xs opacity-80">{row.transcript_translation}</p>}
    </div>
  );
}

function Tile({ query, title, pick }: { query: UseQueryResult<VoiceFeed, Error>; title: string; pick: (data: VoiceFeed) => VoiceFeed['logs_today'] }) {
  return <Panel title={title} tone="kpi" height={150}><Loaded query={query}>{(data) => <Figure metric={pick(data)} size="text-4xl" />}</Loaded></Panel>;
}
