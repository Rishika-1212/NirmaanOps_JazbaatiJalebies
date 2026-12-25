'use client';

import { useQuery } from '@tanstack/react-query';
import { Check, Copy, MapPin, ShieldCheck } from 'lucide-react';
import { QRCodeSVG } from 'qrcode.react';
import { useMemo, useState } from 'react';
import { ApiError, apiRequest } from '@/lib/api/client';
import { useApi, useMe } from '@/lib/api/hooks';
import type { SiteSummary } from '@/lib/api/types';
import { formatDate, formatDateTime, humanise } from '@/lib/format';
import { normalizeRole } from '@/lib/rbac';
import { useT } from './context';
import { ROLE } from './labels';
import { Badge, Empty, Panel, Segmented, SkeletonRows, StatusPill } from './ui_compat';

type AuditWindow = 'daily' | 'weekly' | 'monthly';

interface RawAuditEvent {
  id?: string;
  actor_id?: string | null;
  actor_name?: string | null;
  actor?: string | null;
  command?: string | null;
  action?: string | null;
  entity_type?: string | null;
  entity_label?: string | null;
  entity_id?: string | null;
  occurred_at?: string | null;
  at?: string | null;
  created_at?: string | null;
  reason?: string | null;
  after_json?: Record<string, unknown> | null;
}

interface NormalizedAudit {
  id: string;
  at: string;
  dayKey: string;
  actorId: string | null;
  actorName: string | null;
  action: string;
  entityType: string;
  summary: string;
}

const WINDOW_DAYS: Record<AuditWindow, number> = {
  daily: 1,
  weekly: 7,
  monthly: 30,
};

function unwrapItems(raw: unknown): RawAuditEvent[] {
  if (Array.isArray(raw)) return raw as RawAuditEvent[];
  if (raw && typeof raw === 'object' && Array.isArray((raw as { items?: unknown }).items)) {
    return (raw as { items: RawAuditEvent[] }).items;
  }
  return [];
}

function normalizeAudit(ev: RawAuditEvent, index: number): NormalizedAudit | null {
  const at = ev.occurred_at ?? ev.at ?? ev.created_at ?? '';
  if (!at || Number.isNaN(Date.parse(at))) return null;
  const action = String(ev.command ?? ev.action ?? 'updated');
  const entityType = String(ev.entity_type ?? 'record');
  const label = ev.entity_label ? String(ev.entity_label) : ev.entity_id ? String(ev.entity_id).slice(0, 8) : '';
  const summary = ev.reason
    ? String(ev.reason)
    : label
      ? `${humanise(action)} · ${humanise(entityType)} (${label})`
      : `${humanise(action)} · ${humanise(entityType)}`;
  return {
    id: String(ev.id ?? `${at}-${index}`),
    at,
    dayKey: at.slice(0, 10),
    actorId: ev.actor_id ? String(ev.actor_id) : null,
    actorName: ev.actor_name ? String(ev.actor_name) : ev.actor ? String(ev.actor) : null,
    action,
    entityType,
    summary,
  };
}

export function ProfilePanel() {
  const { t, locale } = useT();
  const me = useMe().data;
  const sitesQuery = useApi<SiteSummary[] | { items: SiteSummary[] }>('sites', '/sites', { staleTime: 60_000 });
  const [windowRange, setWindowRange] = useState<AuditWindow>('daily');
  const [copied, setCopied] = useState(false);

  const roleKey = normalizeRole(me?.role);
  const roleLabel = t(ROLE[roleKey]);

  const allottedSites = useMemo(() => {
    if (me?.site_names && me.site_names.length > 0) return me.site_names;
    const rawSites = Array.isArray(sitesQuery.data) ? sitesQuery.data : sitesQuery.data?.items ?? [];
    if (me?.org_wide) return [];
    const scope = new Set(me?.site_scope_ids ?? []);
    if (scope.size === 0) return [];
    return rawSites.filter((s) => scope.has(s.id)).map((s) => s.name);
  }, [me?.site_names, me?.org_wide, me?.site_scope_ids, sitesQuery.data]);

  const siteSummary = me?.org_wide
    ? t('All sites')
    : allottedSites.length > 0
      ? allottedSites.join(', ')
      : t('No sites allotted yet');

  const shortId = (me?.id ?? '00000000').replace(/-/g, '').slice(0, 8).toUpperCase();
  const memberCode = `NMB-${shortId}-${roleKey}`;
  // Strictly non-secret identity verification badge (never includes PINs or auth tokens).
  const badgePayload = useMemo(
    () =>
      JSON.stringify({
        type: 'NIRMAANOPS_MEMBER_BADGE',
        id: me?.id ?? '',
        name: me?.name ?? '',
        role: roleKey,
        sites: me?.org_wide ? ['ALL'] : allottedSites,
      }),
    [me?.id, me?.name, me?.org_wide, roleKey, allottedSites],
  );

  const copyBadge = async () => {
    try {
      await navigator.clipboard.writeText(memberCode);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  };

  const auditQuery = useQuery<{ items: NormalizedAudit[]; restricted: boolean }, Error>({
    queryKey: ['profile-audit', me?.id, me?.role],
    enabled: Boolean(me?.id),
    staleTime: 30_000,
    queryFn: async ({ signal }) => {
      try {
        const raw = await apiRequest<unknown>('/audit-events', { query: { limit: 200 }, signal });
        const rows = unwrapItems(raw)
          .map(normalizeAudit)
          .filter((item): item is NormalizedAudit => item !== null);
        return { items: rows, restricted: false };
      } catch (error) {
        if (error instanceof ApiError && (error.status === 403 || error.status === 404)) {
          return { items: [], restricted: true };
        }
        throw error;
      }
    },
  });

  const personalEvents = useMemo(() => {
    const all = auditQuery.data?.items ?? [];
    if (!me) return [];
    const meName = me.name.trim().toLowerCase();
    return all.filter((ev) => {
      if (ev.actorId) return ev.actorId === me.id;
      if (ev.actorName && meName) return ev.actorName.trim().toLowerCase() === meName;
      return false;
    });
  }, [auditQuery.data?.items, me]);

  const filteredEvents = useMemo(() => {
    const cutoff = Date.now() - WINDOW_DAYS[windowRange] * 24 * 60 * 60 * 1000;
    return personalEvents
      .filter((ev) => Date.parse(ev.at) >= cutoff)
      .sort((a, b) => Date.parse(b.at) - Date.parse(a.at));
  }, [personalEvents, windowRange]);

  const groupedByDay = useMemo(() => {
    const map = new Map<string, NormalizedAudit[]>();
    for (const ev of filteredEvents) {
      const list = map.get(ev.dayKey) ?? [];
      list.push(ev);
      map.set(ev.dayKey, list);
    }
    return Array.from(map.entries());
  }, [filteredEvents]);

  const initials = (me?.name ?? '')
    .split(/\s+/)
    .map((p) => p.charAt(0))
    .slice(0, 2)
    .join('')
    .toUpperCase();

  return (
    <div className="grid gap-2.5 xl:grid-cols-[minmax(0,380px)_minmax(0,1fr)]">
      <div className="space-y-2.5">
        <Panel title={t('Identity')}>
          <div className="space-y-4 text-sm">
            <div className="flex items-center gap-3.5">
              <span className="grid size-14 shrink-0 place-items-center rounded-full bg-(--accent) text-lg font-semibold text-white">
                {initials || 'U'}
              </span>
              <div className="min-w-0">
                <p className="truncate text-lg font-semibold">{me?.name || t('Account')}</p>
                <span className="mt-1 inline-flex rounded-full bg-white/14 px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-white">
                  {roleLabel}
                </span>
              </div>
            </div>

            <dl className="space-y-3 border-t border-white/12 pt-3">
              <div className="flex items-center justify-between gap-2">
                <dt className="text-xs opacity-75">{t('Account status')}</dt>
                <dd>
                  <StatusPill tone="good">
                    <ShieldCheck size={12} className="mr-1 inline" />
                    {t('Enrolled')}
                  </StatusPill>
                </dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-xs opacity-75">{t('Phone')}</dt>
                <dd className="num">{me?.phone_last4 ? `•••• ${me.phone_last4}` : '••••'}</dd>
              </div>
              <div>
                <dt className="mb-1.5 flex items-center gap-1 text-xs opacity-75">
                  <MapPin size={12} aria-hidden />
                  {t('Allotted sites')}
                </dt>
                <dd className="flex flex-wrap gap-1.5">
                  {me?.org_wide ? (
                    <Badge>{t('All sites')}</Badge>
                  ) : allottedSites.length > 0 ? (
                    allottedSites.map((site) => (
                      <span
                        key={site}
                        className="rounded-full bg-white/12 px-2.5 py-0.5 text-xs font-medium text-white"
                      >
                        {site}
                      </span>
                    ))
                  ) : (
                    <span className="text-xs opacity-70">{siteSummary}</span>
                  )}
                </dd>
              </div>
            </dl>
          </div>
        </Panel>

        <Panel title={t('Member badge')} tone="paper">
          <div className="grid justify-items-center gap-3 text-center text-sm">
            <span className="rounded-2xl bg-white p-3.5 shadow-sm ring-1 ring-black/10">
              <QRCodeSVG
                value={badgePayload}
                size={156}
                level="M"
                title={t('Member badge')}
              />
            </span>
            <div className="w-full rounded-xl bg-black/5 px-3 py-2 text-xs">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[10px] font-semibold uppercase tracking-wider opacity-70">
                  {t('Member code')}
                </span>
                <button
                  type="button"
                  onClick={() => void copyBadge()}
                  className="inline-flex items-center gap-1 rounded-full bg-white px-2 py-0.5 text-[11px] font-medium text-obsidian shadow-xs hover:bg-white/90"
                >
                  {copied ? <Check size={12} className="text-emerald" /> : <Copy size={12} />}
                  {t(copied ? 'Copied' : 'Copy')}
                </button>
              </div>
              <code className="num mt-1 block font-mono text-xs font-semibold text-(--accent)">
                {memberCode}
              </code>
            </div>
            <p className="max-w-xs text-xs opacity-75">
              {t('Non-secret on-site verification badge (ID, role and allotted sites). Contains no PIN or login token.')}
            </p>
          </div>
        </Panel>
      </div>

      <Panel
        title={t('Changes Audit')}
        height={620}
        action={
          <Segmented
            label={t('Period')}
            value={windowRange}
            onChange={setWindowRange}
            options={[
              { value: 'daily', label: t('Daily') },
              { value: 'weekly', label: t('Weekly') },
              { value: 'monthly', label: t('Monthly') },
            ]}
          />
        }
      >
        {auditQuery.isLoading ? (
          <SkeletonRows />
        ) : auditQuery.data?.restricted ? (
          <Empty>
            {t('Your personal activity log is only visible once organisation audit access is enabled for your role.')}
          </Empty>
        ) : groupedByDay.length === 0 ? (
          <Empty>{t('No recorded changes in this period.')}</Empty>
        ) : (
          <div className="space-y-4">
            {groupedByDay.map(([day, items]) => (
              <section key={day}>
                <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-white/60">
                  {formatDate(day, locale, true) ?? day}
                </h3>
                <ul className="divide-y divide-white/10 rounded-2xl bg-white/5 px-3">
                  {items.map((ev) => (
                    <li key={ev.id} className="flex flex-wrap items-baseline justify-between gap-2 py-2.5 text-sm">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge>{humanise(ev.entityType)}</Badge>
                          <span className="font-medium">{humanise(ev.action)}</span>
                        </div>
                        <p className="mt-0.5 text-xs opacity-80">{ev.summary}</p>
                      </div>
                      <time className="num shrink-0 text-xs opacity-75">
                        {formatDateTime(ev.at, locale)}
                      </time>
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </div>
        )}
      </Panel>
    </div>
  );
}
