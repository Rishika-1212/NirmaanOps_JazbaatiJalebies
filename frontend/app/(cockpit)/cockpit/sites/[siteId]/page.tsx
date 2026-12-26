'use client';

import { ArrowLeft, Plus, Upload } from 'lucide-react';
import Link from 'next/link';
import { useParams, useRouter } from 'next/navigation';
import { useEffect, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useCockpit, useErrorText, useT } from '@/components/cockpit/context';
import { SITE_STATUS, TASK_STATUS } from '@/components/cockpit/labels';
import { Pill } from '@/components/cockpit/Pill';
import { ReadOnlyBadge } from '@/components/cockpit/ReadOnlyBadge';
import {
  AsOf,
  Button,
  DataTable,
  Empty,
  Labelled,
  Loaded,
  NotAvailable,
  Overlay,
  PageTitle,
  Panel,
  Quantity,
  Select,
  StatusPill,
  TextInput,
  Warning,
} from '@/components/cockpit/ui_compat';
import { apiRequest, safeHref } from '@/lib/api/client';
import { useAction, useApi, useMe } from '@/lib/api/hooks';
import type { SiteDetail, SiteSummary, StockRow } from '@/lib/api/types';
import { formatDate, formatNumber } from '@/lib/format';
import { newId } from '@/lib/offline/db';
import { canEdit, isReadOnly } from '@/lib/rbac';

const CURING_TOPICS = ['sites', 'audit'];

export default function SitePage() {
  const { t, locale } = useT();
  const router = useRouter();
  const params = useParams<{ siteId?: string }>();
  const rawSiteId = typeof params?.siteId === 'string' ? params.siteId : '';
  let siteId = '';
  try {
    siteId = rawSiteId ? decodeURIComponent(rawSiteId).trim() : '';
  } catch {
    siteId = '';
  }

  const query = useApi<SiteDetail>('sites', siteId ? `/sites/${encodeURIComponent(siteId)}` : null);
  const sites = useApi<SiteSummary[] | { items: SiteSummary[] }>('sites', '/sites', { staleTime: 60_000 });
  const siteRows = Array.isArray(sites.data) ? sites.data : sites.data?.items ?? [];
  const role = useMe().data?.role;
  const canStartCuring = canEdit(role, 'curing');
  const siteReadOnly = isReadOnly(role, 'sites');
  const site = query.data;
  const [addingCuring, setAddingCuring] = useState(false);
  const [addingEvidence, setAddingEvidence] = useState(false);
  const canAddEvidence = canEdit(role, 'curing') || canEdit(role, 'sites') || canEdit(role, 'stock');

  if (!siteId) {
    return (
      <>
        <PageTitle title={t('Site')}>
          <Link href="/cockpit/settings" className="inline-flex items-center gap-1 underline underline-offset-4">
            <ArrowLeft size={14} />
            {t('Sites')}
          </Link>
        </PageTitle>
        <Panel tone="paper" height={240}>
          <div className="grid h-full place-content-center justify-items-center gap-3 text-center text-sm">
            <p>{t('No site was selected.')}</p>
            <Link
              href={siteRows[0] ? `/cockpit/sites/${encodeURIComponent(siteRows[0].id)}` : '/cockpit/settings'}
              className="inline-flex min-h-9 items-center rounded-full bg-obsidian px-4 text-sm font-medium text-white"
            >
              {siteRows[0] ? t('Open {name}', { name: siteRows[0].name }) : t('Add a site in Settings')}
            </Link>
          </div>
        </Panel>
      </>
    );
  }

  return (
    <>
      <PageTitle
        title={site?.name ?? t('Site')}
        actions={
          siteRows.length > 0 ? (
            <Select
              aria-label={t('Choose a site')}
              value={siteId}
              onChange={(event) => router.push(`/cockpit/sites/${encodeURIComponent(event.target.value)}`)}
              className="w-52!"
            >
              {siteRows.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </Select>
          ) : undefined
        }
      >
        <span className="flex min-h-6 flex-wrap items-center gap-3">
          {site && (
            <>
              <span>{site.zone ?? t('zone not available')}</span>
              {site.supervisor_name && <span>{site.supervisor_name}</span>}
              <Pill of={SITE_STATUS[site.status]} />
              <AsOf at={site.as_of} />
            </>
          )}
        </span>
      </PageTitle>

      {query.isError && !site ? (
        <Panel tone="paper" height={240}>
          <div className="grid h-full place-content-center justify-items-center gap-3 text-center text-sm">
            <p>{t('Could not load this site.')}</p>
            <div className="flex gap-2">
              <Button small onClick={() => void query.refetch()}>{t('Try again')}</Button>
              <Link href="/cockpit/settings" className="inline-flex min-h-8 items-center rounded-full bg-obsidian px-3 text-[13px] text-white">
                {t('Manage sites')}
              </Link>
            </div>
          </div>
        </Panel>
      ) : (
        <>
          <div className="grid gap-2.5 xl:grid-cols-[320px_minmax(0,1fr)]">
            <Panel title={t('Attendance today')} tone="kpi" height={190}>
              <Loaded query={query}>
                {({ attendance = { present: null, expected: null, as_of: null } }) => (
                  <div>
                    <p className="text-4xl">
                      {attendance.present === null ? <NotAvailable /> : <span className="num">{formatNumber(attendance.present)}</span>}
                      {attendance.expected !== null && (
                        <span className="text-base opacity-90"> {t('of {n} expected', { n: formatNumber(attendance.expected) })}</span>
                      )}
                    </p>
                    <AsOf at={attendance.as_of} />
                  </div>
                )}
              </Loaded>
            </Panel>
            <Panel
              title={t('Curing')}
              tone="kpi"
              height={190}
              action={
                canStartCuring ? (
                  <Button small look="light" onClick={() => setAddingCuring(true)}>
                    <Plus size={14} />
                    {t('Start curing')}
                  </Button>
                ) : (
                  <ReadOnlyBadge />
                )
              }
            >
              <Loaded query={query}>
                {({ curing = [] }) =>
                  curing.length === 0 ? (
                    <Empty>{t('Nothing is curing. Use Start curing to track a pour.')}</Empty>
                  ) : (
                    <ul className="grid gap-2.5 md:grid-cols-2 2xl:grid-cols-3">
                      {curing.map((item) => (
                        <li key={item.id} className="rounded-2xl bg-obsidian/35 p-3 text-sm">
                          <p className="flex justify-between gap-3 font-medium">
                            {item.element}
                            <span className="num">
                              {item.elapsed_days}/{item.required_days} {t('days')}
                            </span>
                          </p>
                          <span aria-hidden className="my-2 block h-1.5 overflow-hidden rounded-full bg-white/18">
                            <span
                              className={`block h-full origin-left rounded-full ${item.complete ? 'bg-emerald' : 'bg-amber'}`}
                              style={{ transform: `scaleX(${Math.min(1, item.elapsed_days / Math.max(1, item.required_days))})` }}
                            />
                          </span>
                          <p>
                            {item.engineer_approved_at
                              ? t('Formwork removal approved by the engineer on {date}.', { date: formatDate(item.engineer_approved_at, locale) ?? '' })
                              : item.complete
                                ? t("Curing complete. Formwork removal needs the engineer's approval.")
                                : t('Still curing. Keep the formwork in place.')}
                          </p>
                        </li>
                      ))}
                    </ul>
                  )
                }
              </Loaded>
            </Panel>
          </div>

          <div className="mt-2.5 grid gap-2.5 xl:grid-cols-2">
            <Panel title={t('Tasks')} height={360} action={siteReadOnly ? <ReadOnlyBadge /> : undefined}>
              <Loaded query={query}>
                {({ tasks = [] }) => (
                  <DataTable
                    caption={t('Tasks')}
                    rows={tasks}
                    rowKey={(row) => row.id}
                    empty={t('No tasks are planned.')}
                    columns={[
                      {
                        key: 'task',
                        header: t('Task'),
                        render: (row) => (
                          <span className="block max-w-64 whitespace-normal">
                            {row.title}
                            {row.blocked_reason && <span className="block text-xs text-amber">{row.blocked_reason}</span>}
                          </span>
                        ),
                      },
                      { key: 'status', header: t('Status'), render: (row) => <Pill of={TASK_STATUS[row.status]} /> },
                      {
                        key: 'progress',
                        header: t('Progress'),
                        numeric: true,
                        render: (row) =>
                          row.progress_percent === null ? <NotAvailable /> : <span className="num">{formatNumber(row.progress_percent)}%</span>,
                      },
                      { key: 'due', header: t('Due date'), render: (row) => formatDate(row.due_date, locale) ?? <NotAvailable /> },
                    ]}
                  />
                )}
              </Loaded>
            </Panel>
            <Panel title={t('Stock')} height={360} href="/cockpit/stock">
              <Loaded query={query}>
                {({ stock = [] }) => (
                  <DataTable<StockRow>
                    caption={t('Stock')}
                    rows={stock}
                    rowKey={(row) => row.id}
                    empty={t('No stock is recorded.')}
                    columns={[
                      { key: 'material', header: t('Material'), render: (row) => row.material_name },
                      { key: 'book', header: t('Book'), numeric: true, render: (row) => <Quantity value={row.book} unit={row.unit} /> },
                      {
                        key: 'verified',
                        header: t('Verified'),
                        numeric: true,
                        render: (row) => (
                          <>
                            <Quantity value={row.verified} unit={row.unit} />
                            <AsOf at={row.verified_at} className="block" />
                          </>
                        ),
                      },
                    ]}
                  />
                )}
              </Loaded>
            </Panel>
          </div>

          <Panel
            title={t('Evidence')}
            tone="paper"
            height={300}
            className="mt-2.5"
            action={
              canAddEvidence ? (
                <Button small look="dark" onClick={() => setAddingEvidence(true)}>
                  <Upload size={14} />
                  {t('Add evidence')}
                </Button>
              ) : undefined
            }
          >
            <Loaded query={query}>
              {({ evidence = [] }) =>
                evidence.length === 0 ? (
                  <Empty>{t('No photos have been sent yet. Capture site evidence from /field/capture.')}</Empty>
                ) : (
                  <ul className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-6">
                    {evidence.map((item) => {
                      const src = safeHref(item.image_url);
                      return (
                        <li key={item.id} className="text-sm">
                          {src ? (
                            <a href={src} target="_blank" rel="noreferrer">
                              {/* eslint-disable-next-line @next/next/no-img-element */}
                              <img src={src} alt={item.caption ?? t('Site photo')} loading="lazy" className="aspect-4/3 w-full rounded-xl bg-current/8 object-cover" />
                            </a>
                          ) : (
                            <StatusPill tone="plain">{t('not available')}</StatusPill>
                          )}
                          <p className="mt-1">{item.caption}</p>
                          <AsOf at={item.captured_at} />
                        </li>
                      );
                    })}
                  </ul>
                )
              }
            </Loaded>
          </Panel>
        </>
      )}

      {canStartCuring && addingCuring && (
        <StartCuringModal
          tasks={site?.tasks ?? []}
          onClose={() => setAddingCuring(false)}
        />
      )}
      {canAddEvidence && addingEvidence && (
        <AddEvidenceModal
          siteId={siteId}
          onClose={() => setAddingEvidence(false)}
        />
      )}
    </>
  );
}

function AddEvidenceModal({ siteId, onClose }: { siteId: string; onClose: () => void }) {
  const { t } = useT();
  const { notify } = useCockpit();
  const errorText = useErrorText();
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!file) {
      setPreview(null);
      return;
    }
    const url = URL.createObjectURL(file);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  const submit = async () => {
    if (!file) return;
    setError(null);
    const allowed = new Set(['image/jpeg', 'image/png', 'image/webp']);
    const mime = file.type || 'image/jpeg';
    if (!allowed.has(mime)) {
      setError('Choose a JPEG, PNG, or WebP image.');
      return;
    }
    setUploading(true);
    try {
      const ticket = await apiRequest<{
        media_id: string;
        upload_url: string;
        headers: Record<string, string>;
      }>('/media/uploads', {
        method: 'POST',
        idempotencyKey: newId(),
        body: { kind: 'PHOTO', mime, size: file.size, site_id: siteId },
      });
      const putRes = await fetch(ticket.upload_url, {
        method: 'PUT',
        headers: ticket.headers,
        body: file,
        credentials: 'omit',
      });
      if (!putRes.ok) {
        throw new Error(`Upload failed (${putRes.status}). Check storage configuration.`);
      }
      await apiRequest(`/media/${encodeURIComponent(ticket.media_id)}/complete`, {
        method: 'POST',
        idempotencyKey: newId(),
      });
      await apiRequest('/evidence-links', {
        method: 'POST',
        idempotencyKey: newId(),
        body: { media_id: ticket.media_id, entity_type: 'site', entity_id: siteId },
      });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['sites'] }),
        queryClient.invalidateQueries({ queryKey: ['audit'] }),
      ]);
      notify('ok', t('Evidence image uploaded.'));
      onClose();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setUploading(false);
    }
  };

  return (
    <Overlay
      kind="modal"
      title={t('Add site evidence')}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>{t('Cancel')}</Button>
          <Button look="primary" disabled={!file} pending={uploading} onClick={() => void submit()}>
            {t('Upload photo')}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <Labelled label={t('Choose photo (JPEG, PNG, WebP)')}>
          <input
            type="file"
            accept="image/jpeg,image/png,image/webp"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="block w-full rounded-xl border border-(--line) bg-white/80 px-3 py-2 text-sm text-obsidian"
          />
        </Labelled>
        {preview && (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={preview}
            alt="Preview"
            className="aspect-video w-full rounded-xl border border-(--line) object-cover"
          />
        )}
        {error && <Warning>{error}</Warning>}
      </div>
    </Overlay>
  );
}

function StartCuringModal({
  tasks,
  onClose,
}: {
  tasks: SiteDetail['tasks'];
  onClose: () => void;
}) {
  const { t } = useT();
  const { notify } = useCockpit();
  const errorText = useErrorText();
  const create = useAction(CURING_TOPICS);
  const [taskId, setTaskId] = useState(tasks[0]?.id ?? '');
  const [pourDate, setPourDate] = useState(() => new Date().toISOString().slice(0, 10));

  const ready = Boolean(taskId.trim()) && Boolean(pourDate);

  const submit = () => {
    create.mutate(
      {
        path: '/curing',
        body: {
          task_id: taskId.trim(),
          pour_date: pourDate,
        },
      },
      {
        onSuccess: () => {
          notify('ok', t('Curing record started.'));
          onClose();
        },
      },
    );
  };

  return (
    <Overlay
      kind="modal"
      title={t('Start curing record')}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>{t('Cancel')}</Button>
          <Button look="primary" disabled={!ready} pending={create.isPending} onClick={submit}>
            {t('Start curing')}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        {tasks.length > 0 ? (
          <Labelled label={t('Task')}>
            <Select value={taskId} onChange={(event) => setTaskId(event.target.value)}>
              {tasks.map((task) => (
                <option key={task.id} value={task.id}>
                  {task.title}
                </option>
              ))}
            </Select>
          </Labelled>
        ) : (
          <Warning>{t('Add a task for this site before starting a curing record.')}</Warning>
        )}
        <Labelled label={t('Pour date')}>
          <TextInput type="date" value={pourDate} onChange={(event) => setPourDate(event.target.value)} />
        </Labelled>
        {create.error && <Warning>{errorText(create.error)}</Warning>}
      </div>
    </Overlay>
  );
}
