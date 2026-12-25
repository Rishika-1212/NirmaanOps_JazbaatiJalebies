'use client';

import { ArrowRight, RefreshCw, SlidersHorizontal, TriangleAlert } from 'lucide-react';
import { useQueryClient, type UseQueryResult } from '@tanstack/react-query';
import Link from 'next/link';
import { Sparkline } from '@/components/cockpit/charts';
import { CapacityPanel, RunwayPanel } from '@/components/cockpit/charts/panels';
import { useCockpit, useT } from '@/components/cockpit/context';
import { ObligationsPanel } from '@/components/cockpit/ObligationsPanel';
import { SiteMap } from '@/components/cockpit/SiteMap';
import { AsOf, Figure, IconButton, Loaded, MathButton, Money, PageTitle, Panel, Skeleton } from '@/components/cockpit/ui_compat';
import { useApi, useMe } from '@/lib/api/hooks';
import type { CashRunway, Metric, Overview } from '@/lib/api/types';
import { formatDate } from '@/lib/format';
import { canViewFinance, canViewSection } from '@/lib/rbac';

export default function OverviewPage() {
  const { t, locale } = useT();
  const { open } = useCockpit();
  const client = useQueryClient();
  const role = useMe().data?.role;
  const seesFinance = canViewFinance(role);
  const seesRipple = canViewSection(role, 'ripple');
  const seesCases = canViewSection(role, 'cases');
  const seesAssumptions = canViewSection(role, 'assumptions');
  const query = useApi<Overview>('overview', '/overview');
  const deficit = seesFinance ? query.data?.deficit : null;
  const showBottom = seesFinance || seesRipple;

  return (
    <>
      <PageTitle title={t('Operations Dashboard')} actions={
        <>
          {seesRipple && (
            <Link href="/cockpit/ripple" className="inline-flex min-h-10 items-center rounded-full bg-obsidian px-4 text-sm font-medium text-white">{t('Live Twist')}</Link>
          )}
          {seesAssumptions && (
            <IconButton label={t('Assumptions')} onClick={() => open({ kind: 'assumptions' })} className="bg-slate-card text-white"><SlidersHorizontal size={16} /></IconButton>
          )}
          <IconButton label={t('Refresh')} onClick={() => void client.invalidateQueries()} className="bg-slate-card text-white"><RefreshCw size={16} /></IconButton>
        </>
      } />

      {/* Shown only for finance roles (OWNER, ACCOUNTANT) so others see zero 403s or gaps. */}
      {seesFinance && (
        <div role="status" className={`mb-3 flex min-h-12 flex-wrap items-center gap-x-3 gap-y-1 rounded-2xl px-4 py-2 text-sm ${deficit ? 'bg-crimson/14' : 'bg-current/5'}`}>
          {!query.data && <Skeleton className="h-4 w-64" />}
          {query.data && !deficit && <span>{t('No cash deficit is projected in the next 14 days.')} <AsOf at={query.data.safe_to_spend.as_of} /></span>}
          {deficit && (
            <>
              <TriangleAlert size={18} className="text-crimson" />
              <span>{t('Projected cash deficit from {date}', { date: formatDate(deficit.date, locale, true) ?? deficit.date })}: <strong><Money value={deficit.shortfall_inr} /></strong></span>
              <MathButton traceId={deficit.trace_id} /><AsOf at={deficit.as_of} />
              <Link href="/cockpit/cash" className="ml-auto font-medium underline underline-offset-4">{t('Open cash')}</Link>
            </>
          )}
        </div>
      )}

      <div className="grid gap-2.5 md:grid-cols-2 xl:grid-cols-[minmax(340px,1.05fr)_minmax(0,1.3fr)_minmax(280px,0.95fr)]">
        <div className="grid grid-cols-2 gap-2.5">
          <Panel title={t('Overview')} tone="kpi" height={156} className="col-span-2">
            <Loaded query={query}>
              {(data) => (
                <div className="flex flex-wrap gap-x-6 gap-y-1">
                  <Figure metric={data.workers} label={t('Workers')} />
                  <Figure metric={data.sites} label={t('Sites')} />
                  {seesFinance && <Figure metric={data.safe_to_spend} label={t('Safe')} />}
                </div>
              )}
            </Loaded>
          </Panel>
          <Kpi query={query} title={t('Active Gangs')} href="/cockpit/workforce" tone="good" pick={(data) => data.active_gangs} />
          <Kpi query={query} title={t('Pending Logs')} {...(seesCases ? { href: '/cockpit/cases' } : {})} tone="warn" pick={(data) => data.pending_logs} />
        </div>
        <section aria-label={t('Site map')} className="h-[322px] overflow-hidden rounded-[20px]">
          <Loaded query={query}>{(data) => <SiteMap sites={data.site_pins} />}</Loaded>
        </section>
        <CapacityPanel query={query} pick={(data) => data.capacity} title={t('Site Capacity')} height={322} className="md:col-span-2 xl:col-span-1" />
      </div>

      {showBottom && (
        <div className={`mt-2.5 grid gap-2.5 ${seesFinance ? 'xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]' : ''}`}>
          {seesFinance && <ObligationsPanel height={330} />}
          <div className="grid min-w-0 content-start gap-2.5">
            {seesFinance && <DashboardRunway />}
            {seesRipple && (
              <div className="flex min-h-[58px] items-center justify-between gap-3 rounded-[20px] bg-(--panel) px-4 py-2 text-sm text-white">
                <span>{query.data ? (query.data.ripple_note ?? t('Try a change before it happens.')) : <Skeleton className="h-4 w-48" />}</span>
                <Link href="/cockpit/ripple" className="inline-flex min-h-9 shrink-0 items-center gap-2 rounded-full bg-white px-4 font-medium text-obsidian">{t('Open Ripple')}<ArrowRight size={15} /></Link>
              </div>
            )}
          </div>
        </div>
      )}
    </>
  );
}

/** Mounted only for finance roles so `/cash/runway` is never fetched by other roles. */
function DashboardRunway() {
  const runway = useApi<CashRunway>('cash', '/cash/runway?days=14');
  return <RunwayPanel query={runway} height={262} href="/cockpit/cash" />;
}

function Kpi({ query, title, href, tone, pick }: { query: UseQueryResult<Overview, Error>; title: string; href?: string; tone: 'good' | 'warn'; pick: (data: Overview) => Metric }) {
  return (
    <Panel title={title} tone="kpi" height={156} {...(href ? { href } : {})}>
      <Loaded query={query}>
        {(data) => <div className="relative"><Figure metric={pick(data)} size="text-4xl" /><span className="absolute right-0 top-0"><Sparkline series={pick(data).series} tone={tone} /></span></div>}
      </Loaded>
    </Panel>
  );
}
