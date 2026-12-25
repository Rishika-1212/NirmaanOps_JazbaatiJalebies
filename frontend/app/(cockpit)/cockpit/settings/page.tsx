'use client';

import { newId } from '@/lib/offline/db';

import { apiRequest } from '@/lib/api/client';

import dynamic from 'next/dynamic';
import { Settings2 } from 'lucide-react';
import { useEffect, useState } from 'react';
import { AssumptionsPanel } from '@/components/cockpit/AssumptionsPanel';
import { BriefPlayer } from '@/components/cockpit/BriefPlayer';
import { useCockpit, useErrorText, useT } from '@/components/cockpit/context';
import { ROLE, SITE_STATUS } from '@/components/cockpit/labels';
import { Pill } from '@/components/cockpit/Pill';
import { ProfilePanel } from '@/components/cockpit/ProfilePanel';
import { Button, DataTable, Labelled, Loaded, NotAvailable, Overlay, PageTitle, Panel, Segmented, Skeleton, TextInput, Warning } from '@/components/cockpit/ui_compat';
import { useAction, useApi, useMe } from '@/lib/api/hooks';
import type { SiteSummary, UnitRow } from '@/lib/api/types';
import { formatNumber } from '@/lib/format';
import { isOwnerRole, normalizeRole } from '@/lib/rbac';

const loading = () => <Skeleton className="h-[620px] rounded-[20px]" />;
const PeoplePanel = dynamic(() => import('@/components/cockpit/PeoplePanel').then((m) => m.PeoplePanel), { ssr: false, loading });
const ImporterPanel = dynamic(() => import('@/components/cockpit/ImporterPanel').then((m) => m.ImporterPanel), { ssr: false, loading });

const TABS = ['profile', 'people', 'sites', 'import', 'units', 'assumptions', 'brief'] as const;
const LABEL = { profile: 'Profile', people: 'People', sites: 'Sites', import: 'Import', units: 'Units', assumptions: 'Assumptions', brief: 'Daily brief' } as const;

export default function SettingsPage() {
  const { t } = useT();
  const { open } = useCockpit();
  const me = useMe().data;
  const roleKey = me ? normalizeRole(me.role) : null;
  const isOwner = isOwnerRole(me?.role);
  const [tab, setTab] = useState<(typeof TABS)[number]>('profile');

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const requested = new URLSearchParams(window.location.search).get('tab');
    if (requested && TABS.includes(requested as (typeof TABS)[number])) {
      if (requested === 'profile' || isOwner) {
        setTab(requested as (typeof TABS)[number]);
      }
    }
  }, [isOwner]);

  const tabs: ReadonlyArray<(typeof TABS)[number]> = isOwner ? TABS : ['profile'];
  const activeTab: (typeof TABS)[number] = tabs.includes(tab) ? tab : 'profile';

  return (
    <>
      <PageTitle
        title={t('Settings')}
        actions={<Button look="dark" onClick={() => open({ kind: 'preferences' })}><Settings2 size={15} />{t('Preferences')}</Button>}
      >
        {me && (
          <span className="mt-1 inline-flex flex-wrap items-center gap-2 text-sm">
            <span className="font-medium text-(--ink)">{me.name}</span>
            {roleKey && (
              <span className="rounded-full bg-(--accent) px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-white">
                {t(ROLE[roleKey])}
              </span>
            )}
          </span>
        )}
      </PageTitle>
      <div className="mb-3 w-fit max-w-full">
        <Segmented label={t('Settings')} value={activeTab} onChange={setTab} options={tabs.map((value) => ({ value, label: t(LABEL[value]) }))} />
      </div>
      {activeTab === 'profile' && <ProfilePanel />}
      {activeTab === 'people' && isOwner && <PeoplePanel canManage={isOwner} />}
      {activeTab === 'sites' && isOwner && <SitesPanel canManage={isOwner} />}
      {activeTab === 'import' && isOwner && <ImporterPanel />}
      {activeTab === 'units' && isOwner && <UnitsPanel />}
      {activeTab === 'assumptions' && isOwner && <Panel title={t('Assumptions')} tone="paper" height={620}><div className="max-w-2xl"><AssumptionsPanel /></div></Panel>}
      {activeTab === 'brief' && isOwner && <BriefPlayer height={620} />}
    </>
  );
}

const SITE_TOPICS = ['sites', 'overview', 'audit'];

function SitesPanel({ canManage }: { canManage: boolean }) {
  const { t } = useT();
  const query = useApi<SiteSummary[] | { items: SiteSummary[] }>('sites', '/sites');
  const [adding, setAdding] = useState(false);
  return (
    <Panel title={t('Sites')} height={620} action={canManage && <Button small look="light" onClick={() => setAdding(true)}>{t('Add site')}</Button>}>
      <Loaded query={query}>
        {(data) => <DataTable<SiteSummary> caption={t('Sites')} rows={Array.isArray(data) ? data : data.items} rowKey={(row) => row.id} empty={t('No sites have been added yet.')} columns={[
          { key: 'name', header: t('Name'), render: (row) => <span className="font-medium">{row.name}</span> },
          { key: 'zone', header: t('Zone'), render: (row) => row.zone ?? <NotAvailable /> },
          { key: 'location', header: t('Location'), render: (row) => row.lat == null || row.lng == null || Number.isNaN(Number(row.lat)) || Number.isNaN(Number(row.lng)) ? <NotAvailable /> : <span className="num">{Number(row.lat).toFixed(4)}, {Number(row.lng).toFixed(4)}</span> },
          { key: 'supervisor', header: t('Supervisor'), render: (row) => row.supervisor_name ?? <NotAvailable /> },
          { key: 'status', header: t('Status'), render: (row) => <Pill of={SITE_STATUS[row.status]} /> },
        ]} />}
      </Loaded>
      {adding && <AddSite onClose={() => setAdding(false)} />}
    </Panel>
  );
}

function AddSite({ onClose }: { onClose: () => void }) {
  const { t } = useT();
  const { notify } = useCockpit();
  const errorText = useErrorText();
  const add = useAction(SITE_TOPICS);
  const [form, setForm] = useState({ name: '', zone: '', lat: '', lng: '' });
  const [preparing, setPreparing] = useState(false);
  const [projectError, setProjectError] = useState<Error | null>(null);
  const field = (key: keyof typeof form) => ({ value: form[key], onChange: (event: { target: { value: string } }) => setForm((current) => ({ ...current, [key]: event.target.value })) });
  const lat = form.lat.trim() === '' ? null : Number(form.lat);
  const lng = form.lng.trim() === '' ? null : Number(form.lng);
  const located = lat !== null && lng !== null && Number.isFinite(lat) && Number.isFinite(lng) && Math.abs(lat) <= 90 && Math.abs(lng) <= 180;
  const placeOk = located || (lat === null && lng === null);
  const fmtCoord = (value: number): string => value.toFixed(6).replace(/\.?0+$/, '');
  const submit = async (): Promise<void> => {
    setProjectError(null);
    setPreparing(true);
    try {
      const list = await apiRequest<Array<{ id: string }> | { items: Array<{ id: string }> }>('/projects');
      const existing = Array.isArray(list) ? list : list.items ?? [];
      let projectId = existing[0]?.id;
      if (!projectId) {
        const created = await apiRequest<{ id: string }>('/projects', {
          method: 'POST',
          body: { name: 'Primary Project', status: 'ACTIVE' },
          idempotencyKey: newId(),
        });
        projectId = created.id;
      }
      add.mutate(
        {
          path: '/sites',
          body: {
            project_id: projectId,
            name: form.name.trim(),
            zone: form.zone.trim() || null,
            lat: lat === null ? null : fmtCoord(lat),
            lng: lng === null ? null : fmtCoord(lng),
            status: 'ACTIVE',
          },
        },
        { onSuccess: () => { notify('ok', t('Site added.')); onClose(); } },
      );
    } catch (error) {
      setProjectError(error instanceof Error ? error : new Error(String(error)));
    } finally {
      setPreparing(false);
    }
  };
  return (
    <Overlay kind="modal" title={t('Add site')} onClose={onClose}
      footer={<><Button onClick={onClose}>{t('Cancel')}</Button><Button look="primary" disabled={!form.name.trim() || !placeOk} pending={preparing || add.isPending} onClick={() => void submit()}>{t('Add')}</Button></>}>
      <div className="space-y-4">
        <Labelled label={t('Name')}><TextInput maxLength={80} {...field('name')} /></Labelled>
        <Labelled label={t('Zone')} hint={t('Used on the map list when there are no coordinates.')}><TextInput maxLength={80} {...field('zone')} /></Labelled>
        <div className="grid grid-cols-2 gap-3"><Labelled label={t('Latitude')}><TextInput inputMode="decimal" className="num" {...field('lat')} /></Labelled><Labelled label={t('Longitude')}><TextInput inputMode="decimal" className="num" {...field('lng')} /></Labelled></div>
        {!placeOk && <Warning>{t('Enter both coordinates, or leave both empty.')}</Warning>}
        {(projectError || add.error) && <Warning>{errorText((projectError ?? add.error) as Error)}</Warning>}
      </div>
    </Overlay>
  );
}

function UnitsPanel() {
  const { t } = useT();
  const query = useApi<UnitRow[]>('units', '/units');
  return (
    <Panel title={t('Units')} height={620}>
      <Loaded query={query}>
        {(rows) => <DataTable<UnitRow> caption={t('Units')} rows={rows} rowKey={(row) => row.code} empty={t('No units are defined.')} columns={[
          { key: 'code', header: t('Code'), render: (row) => <span className="num">{row.code}</span> },
          { key: 'label', header: t('Name'), render: (row) => row.label },
          { key: 'factor', header: t('Converts to'), render: (row) => row.factor === null || row.base_unit === null ? '–' : <span className="num">1 {row.code} = {formatNumber(row.factor)} {row.base_unit}</span> },
        ]} />}
      </Loaded>
    </Panel>
  );
}
