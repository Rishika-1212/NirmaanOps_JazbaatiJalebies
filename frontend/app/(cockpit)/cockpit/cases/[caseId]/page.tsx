'use client';

import { ArrowLeft, ImageOff, ShieldCheck } from 'lucide-react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useState } from 'react';
import { useCockpit, useErrorText, useT } from '@/components/cockpit/context';
import { CASE_ACTION, CASE_STATUS } from '@/components/cockpit/labels';
import { Pill } from '@/components/cockpit/Pill';
import { ReadOnlyBadge } from '@/components/cockpit/ReadOnlyBadge';
import {
  AsOf,
  Button,
  Empty,
  Labelled,
  Loaded,
  MathButton,
  MetricValue,
  NotAvailable,
  Overlay,
  PageTitle,
  Panel,
  TextArea,
  Warning,
} from '@/components/cockpit/ui_compat';
import { safeHref } from '@/lib/api/client';
import { useAction, useApi, useMe } from '@/lib/api/hooks';
import type { CaseAction, CaseDetail, CaseEvidence } from '@/lib/api/types';
import { formatDateTime, humanise } from '@/lib/format';
import { canEdit, isReadOnly } from '@/lib/rbac';

const TOPICS = ['cases', 'overview', 'obligations', 'audit'];
const KIND = {
  PHOTO: 'Photo',
  TRANSCRIPT: 'Transcript',
  PO: 'Purchase order',
  RECEIPT: 'Receipt',
  BILL: 'Bill',
} as const;
const ORDER = ['PHOTO', 'TRANSCRIPT', 'PO', 'RECEIPT', 'BILL'] as const;
const IRREVERSIBLE = new Set<CaseAction>(['APPROVE', 'REJECT', 'DISMISS']);
const MIN_REASON = 3;

export default function CasePage() {
  const { t, locale } = useT();
  const { notify } = useCockpit();
  const me = useMe();
  const params = useParams<{ caseId?: string }>();
  const rawCaseId = typeof params?.caseId === 'string' ? params.caseId : '';
  let decodedId = '';
  try {
    decodedId = rawCaseId ? decodeURIComponent(rawCaseId).trim() : '';
  } catch {
    decodedId = '';
  }

  const path = decodedId ? `/cases/${encodeURIComponent(decodedId)}` : null;
  const query = useApi<CaseDetail>('cases', path);
  const decide = useAction(TOPICS);
  const [action, setAction] = useState<CaseAction | null>(null);
  const data = query.data;
  const role = me.data?.role;
  const isOwner = String(role ?? '').toUpperCase() === 'OWNER';
  const editable = canEdit(role, 'cases');
  const readOnly = isReadOnly(role, 'cases');

  const confirm = (reason: string): void => {
    if (!data || !action || !path) return;
    decide.mutate(
      { path: `${path}/decision`, body: { action, reason, expected_version: data.version } },
      {
        onSuccess: () => {
          setAction(null);
          notify('ok', t('Decision recorded.'));
        },
      },
    );
  };

  if (!decodedId) {
    return (
      <>
        <PageTitle title={t('Case')}>
          <Link href="/cockpit/cases" className="inline-flex items-center gap-1 underline underline-offset-4">
            <ArrowLeft size={14} />
            {t('Cases')}
          </Link>
        </PageTitle>
        <Panel tone="paper" height={240}>
          <div className="grid h-full place-content-center justify-items-center gap-3 text-center text-sm">
            <p>{t('No case was selected.')}</p>
            <Link
              href="/cockpit/cases"
              className="inline-flex min-h-9 items-center gap-1.5 rounded-full bg-obsidian px-4 text-sm font-medium text-white"
            >
              <ArrowLeft size={14} />
              {t('Back to cases')}
            </Link>
          </div>
        </Panel>
      </>
    );
  }

  return (
    <>
      <PageTitle
        title={data?.title ?? t('Case')}
        actions={
          editable ? (
            data?.allowed_actions.map((item) => (
              <Button
                key={item}
                look={item === 'APPROVE' ? 'primary' : 'outline'}
                onClick={() => {
                  decide.reset();
                  setAction(item);
                }}
              >
                {t(CASE_ACTION[item])}
              </Button>
            ))
          ) : readOnly ? (
            <ReadOnlyBadge tone="paper" />
          ) : undefined
        }
      >
        <span className="flex min-h-6 flex-wrap items-center gap-3">
          <Link href="/cockpit/cases" className="inline-flex items-center gap-1 underline underline-offset-4">
            <ArrowLeft size={14} />
            {t('Cases')}
          </Link>
          {data && (
            <>
              <span className="num">{data.ref}</span>
              {data.site_name && <span>{data.site_name}</span>}
              <Pill of={CASE_STATUS[data.status]} />
            </>
          )}
        </span>
      </PageTitle>

      {query.isError && !data ? (
        <Panel tone="paper" height={260}>
          <div className="grid h-full place-content-center justify-items-center gap-3 text-center text-sm">
            <p>{t('Could not load this case. It may have been removed or belongs to another site.')}</p>
            <div className="flex flex-wrap justify-center gap-2">
              <Button small onClick={() => void query.refetch()}>{t('Try again')}</Button>
              <Link
                href="/cockpit/cases"
                className="inline-flex min-h-8 items-center gap-1.5 rounded-full bg-obsidian px-3 text-[13px] font-medium text-white"
              >
                <ArrowLeft size={14} />
                {t('Back to cases')}
              </Link>
            </div>
          </div>
        </Panel>
      ) : (
        <>
          <Panel title={t('Signals, each in its own unit')} tone="kpi" height={250}>
            <Loaded query={query}>
              {(detail) => (
                <>
                  {detail.summary && <p className="mb-3 max-w-3xl text-sm">{detail.summary}</p>}
                  {detail.signals.length === 0 ? (
                    <Empty>{t('No measured differences are attached.')}</Empty>
                  ) : (
                    <ul className="grid gap-2.5 md:grid-cols-2 xl:grid-cols-3">
                      {detail.signals.map((signal) => (
                        <li key={signal.id} className="rounded-2xl bg-obsidian/35 p-3 text-sm">
                          <p className="flex items-center justify-between font-medium">
                            {signal.label}
                            <MathButton traceId={signal.observed.trace_id} />
                          </p>
                          <dl className="mt-1 grid grid-cols-2 gap-2">
                            <div>
                              <dt className="text-xs opacity-90">{t('Recorded')}</dt>
                              <dd className="text-xl">
                                <MetricValue metric={signal.observed} compact={false} />
                              </dd>
                            </div>
                            <div>
                              <dt className="text-xs opacity-90">{t('Expected')}</dt>
                              <dd className="text-xl">
                                <MetricValue metric={signal.expected} compact={false} />
                              </dd>
                            </div>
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
                    return items.length === 0 ? (
                      <Empty>{t('Not provided')}</Empty>
                    ) : (
                      <div className="space-y-4">
                        {items.map((item) => (
                          <Evidence key={item.id} item={item} />
                        ))}
                      </div>
                    );
                  }}
                </Loaded>
              </Panel>
            ))}
          </div>

          <Panel title={t('History')} tone="paper" height={240} className="mt-2.5">
            <Loaded query={query}>
              {(detail) =>
                detail.history.length === 0 ? (
                  <Empty>{t('No decisions yet.')}</Empty>
                ) : (
                  <ol className="divide-y divide-(--line) text-sm">
                    {detail.history.map((entry) => (
                      <li key={entry.id} className="flex flex-wrap gap-x-4 gap-y-1 py-2.5">
                        <time className="num text-[13px] opacity-85">
                          {formatDateTime(entry.at, locale)}
                        </time>
                        <span className="font-medium">{entry.actor}</span>
                        <span>{humanise(entry.action)}</span>
                        {entry.reason && <span className="w-full opacity-90">{entry.reason}</span>}
                      </li>
                    ))}
                  </ol>
                )
              }
            </Loaded>
          </Panel>

          <div className="mt-4 flex items-start gap-3 rounded-2xl border border-amber-300/40 bg-amber-500/10 p-4 text-sm">
            <ShieldCheck size={18} className="mt-0.5 shrink-0 text-amber" />
            <div>
              <div className="font-semibold text-(--ink)">{t('Owner 2-Step Approval Guard')}</div>
              <p className="mt-1 text-xs opacity-85">
                {t('Review variance math, attached evidence, and site scope. Decisions require a written audit reason and a second explicit confirmation step.')}
              </p>
            </div>
          </div>
        </>
      )}

      {action && data && (
        <OwnerApprovalDialog
          action={action}
          detail={data}
          requireTwoStep={isOwner || IRREVERSIBLE.has(action)}
          pending={decide.isPending}
          error={decide.error}
          onConfirm={confirm}
          onClose={() => setAction(null)}
        />
      )}
    </>
  );
}

function OwnerApprovalDialog({
  action,
  detail,
  requireTwoStep,
  pending,
  error,
  onConfirm,
  onClose,
}: {
  action: CaseAction;
  detail: CaseDetail;
  requireTwoStep: boolean;
  pending: boolean;
  error: Error | null;
  onConfirm: (reason: string) => void;
  onClose: () => void;
}) {
  const { t } = useT();
  const errorText = useErrorText();
  const [reason, setReason] = useState('');
  const [reviewed, setReviewed] = useState(false);
  const [step, setStep] = useState<1 | 2>(1);

  const trimmed = reason.trim();
  const step1Ready = trimmed.length >= MIN_REASON && (!requireTwoStep || reviewed);
  const label = t(CASE_ACTION[action]);

  const footer =
    step === 1 ? (
      <>
        <Button onClick={onClose}>{t('Cancel')}</Button>
        <Button
          look="primary"
          disabled={!step1Ready}
          pending={pending}
          onClick={() => {
            if (requireTwoStep) setStep(2);
            else onConfirm(trimmed);
          }}
        >
          {requireTwoStep ? t('Continue to confirm') : label}
        </Button>
      </>
    ) : (
      <>
        <Button onClick={() => setStep(1)} disabled={pending}>
          {t('Back')}
        </Button>
        <Button look="primary" pending={pending} onClick={() => onConfirm(trimmed)}>
          {t('Confirm {action}', { action: label })}
        </Button>
      </>
    );

  return (
    <Overlay
      kind="modal"
      title={step === 1 ? `${label}: ${detail.ref}` : t('Final confirmation: {ref}', { ref: detail.ref })}
      onClose={onClose}
      footer={footer}
    >
      <div className="space-y-4 text-sm">
        <div className="flex items-center justify-between rounded-xl bg-current/6 px-3 py-2 text-xs">
          <span>
            {t('Step {n} of {total}', { n: step, total: requireTwoStep ? 2 : 1 })}
          </span>
          <span className="num">
            {detail.signals.length} {t('signals')} · {detail.evidence.length} {t('evidence items')}
          </span>
        </div>

        {step === 1 ? (
          <>
            <Labelled label={t('Reason')} hint={t('Required. Stored permanently in the audit trail.')}>
              <TextArea
                autoFocus
                value={reason}
                maxLength={500}
                onChange={(event) => setReason(event.target.value)}
              />
            </Labelled>
            {requireTwoStep && (
              <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-amber-400/40 bg-amber-500/10 p-3 text-xs leading-relaxed">
                <input
                  type="checkbox"
                  checked={reviewed}
                  onChange={(event) => setReviewed(event.target.checked)}
                  className="mt-0.5 size-4 accent-(--accent)"
                />
                <span>
                  {t('I have reviewed the variance figures, attached evidence, and site scope for {ref}.', {
                    ref: detail.ref,
                  })}
                </span>
              </label>
            )}
          </>
        ) : (
          <div className="space-y-3">
            <Warning>
              <p className="font-medium">
                {t('This decision is recorded in the append-only audit trail.')}
              </p>
              <p className="mt-1 text-xs opacity-90">
                {t('Action: {action} · Site: {site}', {
                  action: label,
                  site: detail.site_name ?? t('not available'),
                })}
              </p>
            </Warning>
            <div className="rounded-xl border border-(--line) p-3">
              <p className="text-xs opacity-75">{t('Audit reason')}</p>
              <p className="mt-1 whitespace-pre-wrap">{trimmed}</p>
            </div>
          </div>
        )}

        {error && <Warning>{errorText(error)}</Warning>}
      </div>
    </Overlay>
  );
}

function Evidence({ item }: { item: CaseEvidence }) {
  const image = safeHref(item.image_url);
  const audio = safeHref(item.audio_url);
  return (
    <article className="text-sm">
      <h3 className="font-medium">{item.title}</h3>
      <AsOf at={item.captured_at} />
      {image && (
        <a href={image} target="_blank" rel="noreferrer" className="mt-2 block">
          <EvidenceImage src={image} alt={item.title} />
        </a>
      )}
      {audio && <audio controls preload="none" src={audio} className="mt-2 h-9 w-full" />}
      {item.transcript && (
        <blockquote className="mt-2 rounded-xl bg-white/8 p-3 leading-relaxed">
          {item.transcript}
          {item.transcript_translation && (
            <span className="mt-1 block opacity-85">{item.transcript_translation}</span>
          )}
        </blockquote>
      )}
      {item.lines.length > 0 && (
        <dl className="mt-2 divide-y divide-white/12">
          {item.lines.map((line) => (
            <div key={line.label} className="flex justify-between gap-3 py-1.5">
              <dt className="opacity-85">{line.label}</dt>
              <dd className="num text-right">{line.value ?? <NotAvailable />}</dd>
            </div>
          ))}
        </dl>
      )}
    </article>
  );
}

function EvidenceImage({ src, alt }: { src: string; alt: string }) {
  const { t } = useT();
  const [failed, setFailed] = useState(false);

  if (failed) {
    return (
      <div className="grid aspect-4/3 w-full place-content-center justify-items-center gap-1 rounded-xl bg-white/8 text-xs opacity-80">
        <ImageOff size={18} />
        <span>{t('Image unavailable')}</span>
      </div>
    );
  }

  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={src}
      alt={alt}
      loading="lazy"
      onError={() => setFailed(true)}
      className="aspect-4/3 w-full rounded-xl bg-white/8 object-cover"
    />
  );
}
