'use client';

import { useParams, useRouter } from 'next/navigation';
import { useT } from '@/components/cockpit/context';
import { SITE_STATUS, TASK_STATUS } from '@/components/cockpit/labels';
import { Pill } from '@/components/cockpit/Pill';
import { AsOf, DataTable, Empty, Loaded, NotAvailable, PageTitle, Panel, Quantity, Select, StatusPill } from '@/components/cockpit/ui_compat';
import { safeHref } from '@/lib/api/client';
import { useApi } from '@/lib/api/hooks';
import type { SiteDetail, SiteSummary, StockRow } from '@/lib/api/types';
import { formatDate, formatNumber } from '@/lib/format';

export default function SitePage() {
  const { t, locale } = useT();
  const router = useRouter();
  const params = useParams<{ siteId: string }>();
  const siteId = decodeURIComponent(params.siteId);
  const query = useApi<SiteDetail>('sites', `/sites/${encodeURIComponent(siteId)}`);
  const sites = useApi<SiteSummary[] | { items: SiteSummary[] }>('sites', '/sites', { staleTime: 60_000 });
  const siteRows = Array.isArray(sites.data) ? sites.data : sites.data?.items ?? [];
  const site = query.data;

  return (
    <>
      <PageTitle title={site?.name ?? t('Site')} actions={
        <Select aria-label={t('Choose a site')} value={siteId} onChange={(event) => router.push(`/cockpit/sites/${encodeURIComponent(event.target.value)}`)} className="w-52!">
          {siteRows.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </Select>
      }>
        <span className="flex min-h-6 flex-wrap items-center gap-3">{site && <><span>{site.zone ?? t('zone not available')}</span>{site.supervisor_name && <span>{site.supervisor_name}</span>}<Pill of={SITE_STATUS[site.status]} /><AsOf at={site.as_of} /></>}</span>
      </PageTitle>

      <div className="grid gap-2.5 xl:grid-cols-[320px_minmax(0,1fr)]">
        <Panel title={t('Attendance today')} tone="kpi" height={190}>
          <Loaded query={query}>
            {({ attendance = { present: null, expected: null, as_of: null } }) => (
              <div>
                <p className="text-4xl">{attendance.present === null ? <NotAvailable /> : <span className="num">{formatNumber(attendance.present)}</span>}{attendance.expected !== null && <span className="text-base opacity-90"> {t('of {n} expected', { n: formatNumber(attendance.expected) })}</span>}</p>
                <AsOf at={attendance.as_of} />
              </div>
            )}
          </Loaded>
        </Panel>
        <Panel title={t('Curing')} tone="kpi" height={190}>
          <Loaded query={query}>
            {({ curing = [] }) => curing.length === 0 ? <Empty>{t('Nothing is curing.')}</Empty> : (
              <ul className="grid gap-2.5 md:grid-cols-2 2xl:grid-cols-3">
                {curing.map((item) => (
                  <li key={item.id} className="rounded-2xl bg-obsidian/35 p-3 text-sm">
                    <p className="flex justify-between gap-3 font-medium">{item.element}<span className="num">{item.elapsed_days}/{item.required_days} {t('days')}</span></p>
                    <span aria-hidden className="my-2 block h-1.5 overflow-hidden rounded-full bg-white/18"><span className={`block h-full origin-left rounded-full ${item.complete ? 'bg-emerald' : 'bg-amber'}`} style={{ transform: `scaleX(${Math.min(1, item.elapsed_days / Math.max(1, item.required_days))})` }} /></span>
                    <p>{item.engineer_approved_at
                      ? t('Formwork removal approved by the engineer on {date}.', { date: formatDate(item.engineer_approved_at, locale) ?? '' })
                      : item.complete
                        ? t("Curing complete. Formwork removal needs the engineer's approval.")
                        : t('Still curing. Keep the formwork in place.')}</p>
                  </li>
                ))}
              </ul>
            )}
          </Loaded>
        </Panel>
      </div>

      <div className="mt-2.5 grid gap-2.5 xl:grid-cols-2">
        <Panel title={t('Tasks')} height={360}>
          <Loaded query={query}>
            {({ tasks = [] }) => <DataTable caption={t('Tasks')} rows={tasks} rowKey={(row) => row.id} empty={t('No tasks are planned.')} columns={[
              { key: 'task', header: t('Task'), render: (row) => <span className="block max-w-64 whitespace-normal">{row.title}{row.blocked_reason && <span className="block text-xs text-amber">{row.blocked_reason}</span>}</span> },
              { key: 'status', header: t('Status'), render: (row) => <Pill of={TASK_STATUS[row.status]} /> },
              { key: 'progress', header: t('Progress'), numeric: true, render: (row) => row.progress_percent === null ? <NotAvailable /> : <span className="num">{formatNumber(row.progress_percent)}%</span> },
              { key: 'due', header: t('Due date'), render: (row) => formatDate(row.due_date, locale) ?? <NotAvailable /> },
            ]} />}
          </Loaded>
        </Panel>
        <Panel title={t('Stock')} height={360} href="/cockpit/stock">
          <Loaded query={query}>
            {({ stock = [] }) => <DataTable<StockRow> caption={t('Stock')} rows={stock} rowKey={(row) => row.id} empty={t('No stock is recorded.')} columns={[
              { key: 'material', header: t('Material'), render: (row) => row.material_name },
              { key: 'book', header: t('Book'), numeric: true, render: (row) => <Quantity value={row.book} unit={row.unit} /> },
              { key: 'verified', header: t('Verified'), numeric: true, render: (row) => <><Quantity value={row.verified} unit={row.unit} /><AsOf at={row.verified_at} className="block" /></> },
            ]} />}
          </Loaded>
        </Panel>
      </div>

      <Panel title={t('Evidence')} tone="paper" height={300} className="mt-2.5">
        <Loaded query={query}>
          {({ evidence = [] }) => evidence.length === 0 ? <Empty>{t('No photos have been sent.')}</Empty> : (
            <ul className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-6">
              {evidence.map((item) => {
                const src = safeHref(item.image_url);
                return (
                  <li key={item.id} className="text-sm">
                    {src
                      // eslint-disable-next-line @next/next/no-img-element
                      ? <a href={src} target="_blank" rel="noreferrer"><img src={src} alt={item.caption ?? t('Site photo')} loading="lazy" className="aspect-4/3 w-full rounded-xl bg-current/8 object-cover" /></a>
                      : <StatusPill tone="plain">{t('not available')}</StatusPill>}
                    <p className="mt-1">{item.caption}</p><AsOf at={item.captured_at} />
                  </li>
                );
              })}
            </ul>
          )}
        </Loaded>
      </Panel>
    </>
  );
}
