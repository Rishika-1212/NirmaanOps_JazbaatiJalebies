'use client';

import { ArrowLeft, ImageOff } from 'lucide-react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useState } from 'react';
import { useCockpit, useT } from '@/components/cockpit/context';
import { CASE_ACTION, CASE_STATUS } from '@/components/cockpit/labels';
import { Pill } from '@/components/cockpit/Pill';
import { ReasonDialog } from '@/components/cockpit/ReasonDialog';
import { AsOf, Button, Empty, Loaded, MathButton, MetricValue, NotAvailable, PageTitle, Panel } from '@/components/cockpit/ui_compat';
import { safeHref } from '@/lib/api/client';
import { useAction, useApi } from '@/lib/api/hooks';
import type { CaseAction, CaseDetail, CaseEvidence } from '@/lib/api/types';
import { formatDateTime, humanise } from '@/lib/format';

const TOPICS = ['cases', 'overview', 'obligations', 'audit'];
const KIND = { PHOTO: 'Photo', TRANSCRIPT: 'Transcript', PO: 'Purchase order', RECEIPT: 'Receipt', BILL: 'Bill' } as const;
const ORDER = ['PHOTO', 'TRANSCRIPT', 'PO', 'RECEIPT', 'BILL'] as const;

export default function CasePage() {
  const { t, locale } = useT();
  const { notify } = useCockpit();
  const { caseId } = useParams<{ caseId: string }>();
  const path = `/cases/${encodeURIComponent(decodeURIComponent(caseId))}`;
  const query = useApi<CaseDetail>('cases', path);
  const decide = useAction(TOPICS);
  const [action, setAction] = useState<CaseAction | null>(null);
  const data = query.data;

  const confirm = (reason: string): void => {
    if (!data || !action) return;
    decide.mutate({ path: `${path}/decision`, body: { action, reason, expected_version: data.version } }, {
      onSuccess: () => {
        setAction(null);
        notify('ok', t('Decision recorded.'));
      },
    });
  };

  return (
    <>
      <PageTitle title={data?.title ?? t('Case')} actions={data?.allowed_actions.map((item) => (
        <Button key={item} look={item === 'APPROVE' ? 'primary' : 'outline'} onClick={() => { decide.reset(); setAction(item); }}>{t(CASE_ACTION[item])}</Button>
      ))}>
        <span className="flex min-h-6 flex-wrap items-center gap-3">
          <Link href="/cockpit/cases" className="inline-flex items-center gap-1 underline underline-offset-4"><ArrowLeft size={14} />{t('Cases')}</Link>
          {data && <><span className="num">{data.ref}</span>{data.site_name && <span>{data.site_name}</span>}<Pill of={CASE_STATUS[data.status]} /></>}
        </span>
      </PageTitle>

      <Panel title={t('Signals, each in its own unit')} tone="kpi" height={250}>
        <Loaded query={query}>
          {(detail) => (
            <>
              {detail.summary && <p className="mb-3 max-w-3xl text-sm">{detail.summary}</p>}
              {detail.signals.length === 0 ? <Empty>{t('No measured differences are attached.')}</Empty> : (
                <ul className="grid gap-2.5 md:grid-cols-2 xl:grid-cols-3">
                  {detail.signals.map((signal) => (
                    <li key={signal.id} className="rounded-2xl bg-obsidian/35 p-3 text-sm">
                      <p className="flex items-center justify-between font-medium">{signal.label}<MathButton traceId={signal.observed.trace_id} /></p>
                      <dl className="mt-1 grid grid-cols-2 gap-2">
                        <div><dt className="text-xs opacity-90">{t('Recorded')}</dt><dd className="text-xl"><MetricValue metric={signal.observed} compact={false} /></dd></div>
                        <div><dt className="text-xs opacity-90">{t('Expected')}</dt><dd className="text-xl"><MetricValue metric={signal.expected} compact={false} /></dd></div>
                      </dl>
                      {signal.explanation && <p className="mt-1 opacity-95">{signal.explanation}</p>}
                      <AsOf at={signal.observed.as_of} />
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </Loaded>
      </Panel>

      <h2 className="mb-2 mt-5 text-lg font-normal">{t('Side by side')}</h2>
      <div className="grid gap-2.5 md:grid-cols-2 xl:grid-cols-5">
        {ORDER.map((kind) => (
          <Panel key={kind} title={t(KIND[kind])} height={380}>
            <Loaded query={query}>
              {(detail) => {
                const items = detail.evidence.filter((item) => item.kind === kind);
                return items.length === 0 ? <Empty>{t('Not provided')}</Empty> : <div className="space-y-4">{items.map((item) => <Evidence key={item.id} item={item} />)}</div>;
              }}
            </Loaded>
          </Panel>
        ))}
      </div>

      <Panel title={t('History')} tone="paper" height={240} className="mt-2.5">
        <Loaded query={query}>
          {(detail) => detail.history.length === 0 ? <Empty>{t('No decisions yet.')}</Empty> : (
            <ol className="divide-y divide-(--line) text-sm">
              {detail.history.map((entry) => (
                <li key={entry.id} className="flex flex-wrap gap-x-4 gap-y-1 py-2.5"><time className="num text-[13px] opacity-85">{formatDateTime(entry.at, locale)}</time><span className="font-medium">{entry.actor}</span><span>{humanise(entry.action)}</span>{entry.reason && <span className="w-full opacity-90">{entry.reason}</span>}</li>
              ))}
            </ol>
          )}
        </Loaded>
      </Panel>

      {action && <ReasonDialog title={`${t(CASE_ACTION[action])}: ${data?.ref ?? ''}`} confirmLabel={t(CASE_ACTION[action])} pending={decide.isPending} error={decide.error} onConfirm={confirm} onClose={() => setAction(null)} />}
    </>
  );
}

function Evidence({ item }: { item: CaseEvidence }) {
  const image = safeHref(item.image_url);
  const audio = safeHref(item.audio_url);
  return (
    <article className="text-sm">
      <h3 className="font-medium">{item.title}</h3>
      <AsOf at={item.captured_at} />
      {image && <a href={image} target="_blank" rel="noreferrer" className="mt-2 block"><EvidenceImage src={image} alt={item.title} /></a>}
      {audio && <audio controls preload="none" src={audio} className="mt-2 h-9 w-full" />}
      {item.transcript && <blockquote className="mt-2 rounded-xl bg-white/8 p-3 leading-relaxed">{item.transcript}{item.transcript_translation && <span className="mt-1 block opacity-85">{item.transcript_translation}</span>}</blockquote>}
      {item.lines.length > 0 && (
        <dl className="mt-2 divide-y divide-white/12">
          {item.lines.map((line) => <div key={line.label} className="flex justify-between gap-3 py-1.5"><dt className="opacity-85">{line.label}</dt><dd className="num text-right">{line.value ?? <NotAvailable />}</dd></div>)}
        </dl>
      )}
    </article>
  );
}

function EvidenceImage({ src, alt }: { src: string; alt: string }) {
  const { t } = useT();
  const [failed, setFailed] = useState(false);
  if (failed) return <span className="grid aspect-4/3 place-content-center justify-items-center gap-2 rounded-xl bg-white/8 text-xs"><ImageOff size={22} />{t('The photo could not be loaded.')}</span>;
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={src} alt={alt} loading="lazy" onError={() => setFailed(true)} className="aspect-4/3 w-full rounded-xl bg-white/8 object-cover" />;
}
