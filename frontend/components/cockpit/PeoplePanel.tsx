'use client';

import { apiRequest } from '@/lib/api/client';
import { QrCode, UserPlus } from 'lucide-react';
import { QRCodeSVG } from 'qrcode.react';
import { useEffect, useState } from 'react';
import { safeHref } from '@/lib/api/client';
import { useAction, useApi } from '@/lib/api/hooks';
import type { Enrolment, Role, UserRow } from '@/lib/api/types';
import { formatDateTime } from '@/lib/format';
import { useCockpit, useErrorText, useT } from './context';
import { ROLE } from './labels';
import { Button, DataTable, Labelled, Loaded, Overlay, Panel, Select, StatusPill, TextInput, Warning } from './ui_compat';

const TOPICS = ['users', 'audit'];
const ROLES = Object.keys(ROLE) as Role[];

function normalizeUser(raw: UserRow | Record<string, unknown>): UserRow {
  const rec = raw as Record<string, unknown>;
  const roleVal = String(rec.role ?? 'SUPERVISOR');
  const role: Role = ROLES.includes(roleVal as Role) ? (roleVal as Role) : 'SUPERVISOR';
  const phoneStr = typeof rec.phone === 'string' ? rec.phone : null;
  const phoneLast4 = rec.phone_last4 != null
    ? String(rec.phone_last4)
    : (phoneStr && phoneStr.length >= 4 ? phoneStr.slice(-4) : null);
  return {
    id: String(rec.id ?? ''),
    name: String(rec.name ?? rec.full_name ?? 'User'),
    role,
    phone_last4: phoneLast4,
    site_names: Array.isArray(rec.site_names) ? rec.site_names.map(String) : [],
    enrolled_at: rec.enrolled_at ? String(rec.enrolled_at) : null,
    active: typeof rec.active === 'boolean' ? rec.active : !['DISABLED', 'REVOKED', 'SUSPENDED', 'INACTIVE'].includes(String(rec.status ?? '').toUpperCase()),
  };
}

export function PeoplePanel({ canManage }: { canManage: boolean }) {
  const { t, locale } = useT();
  const query = useApi<UserRow[] | { items: Array<UserRow | Record<string, unknown>> }>('users', '/users');
  const [adding, setAdding] = useState(false);
  const [enrolling, setEnrolling] = useState<UserRow | null>(null);
  return (
    <Panel title={t('People')} height={620} action={canManage && <Button small look="light" onClick={() => setAdding(true)}><UserPlus size={15} />{t('Add person')}</Button>}>
      <Loaded query={query}>
        {(data) => <DataTable<UserRow> caption={t('People')} rows={(Array.isArray(data) ? data : data.items ?? []).map(normalizeUser)} rowKey={(row) => row.id} empty={t('No people have been added.')} columns={[
          { key: 'name', header: t('Name'), render: (row) => <span className="font-medium">{row.name}</span> },
          { key: 'role', header: t('Role'), render: (row) => t(ROLE[row.role]) },
          { key: 'phone', header: t('Phone'), render: (row) => <span className="num">{row.phone_last4 ? `•••• ${row.phone_last4}` : '–'}</span> },
          { key: 'sites', header: t('Sites'), render: (row) => row.site_names.join(', ') || '–' },
          { key: 'enrolled', header: t('Phone enrolled'), render: (row) => row.enrolled_at ? <span className="num text-[13px]">{formatDateTime(row.enrolled_at, locale)}</span> : <StatusPill tone="warn">{t('Not yet')}</StatusPill> },
          ...(canManage ? [{ key: 'action', header: t('Action'), render: (row: UserRow) => <Button small disabled={!row.active} onClick={() => setEnrolling(row)}><QrCode size={14} />{t('Enrol phone')}</Button> }] : []),
        ]} />}
      </Loaded>
      {adding && <AddPerson onClose={() => setAdding(false)} />}
      {enrolling && <EnrolPhone user={enrolling} onClose={() => setEnrolling(null)} />}
    </Panel>
  );
}

function AddPerson({ onClose }: { onClose: () => void }) {
  const { t } = useT();
  const { notify } = useCockpit();
  const errorText = useErrorText();
  const add = useAction(TOPICS);
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [role, setRole] = useState<Role>('SUPERVISOR');
  const [sites, setSites] = useState<Array<{ id: string; name: string }>>([]);
  const [siteId, setSiteId] = useState('');
  useEffect(() => {
    void (async () => {
      try {
        const data = await apiRequest<Array<{ id?: string; site_id?: string; name?: string }> | { items?: Array<{ id?: string; site_id?: string; name?: string }>; sites?: Array<{ id?: string; site_id?: string; name?: string }> }>('/sites');
        const rows = Array.isArray(data) ? data : (data?.items ?? data?.sites ?? []);
        const clean = rows.map((s: { id?: string; site_id?: string; name?: string }) => ({ id: String(s.id ?? s.site_id ?? ''), name: String(s.name ?? 'Site') })).filter((s: { id: string }) => Boolean(s.id));
        setSites(clean);
        if (clean[0]?.id) setSiteId(clean[0].id);
      } catch {}
    })();
  }, []);
  const needsSite = role !== 'OWNER' && role !== 'ACCOUNTANT';
  const digits = phone.replace(/\D/g, '').slice(-10);
  const errDetails = (() => {
    const err = add.error as { details?: Array<{ field?: string; issue?: string }>; message?: string } | null;
    if (!err) return null;
    if (Array.isArray(err.details) && err.details.length > 0) {
      return err.details.map((d) => `${d.field ? `${d.field}: ` : ''}${d.issue ?? ''}`).join(' | ');
    }
    return errorText(add.error);
  })();
  return (
    <Overlay kind="modal" title={t('Add person')} onClose={onClose}
      footer={<><Button onClick={onClose}>{t('Cancel')}</Button><Button look="primary" disabled={!name.trim() || digits.length !== 10} pending={add.isPending} onClick={() => add.mutate({ path: '/users', body: { full_name: name.trim(), phone: `+91${digits}`, role, ...(needsSite && siteId ? { site_scope_ids: [siteId] } : {}) } }, { onSuccess: () => { notify('ok', t('Person added.')); onClose(); } })}>{t('Add')}</Button></>}>
      <div className="space-y-4">
        <Labelled label={t('Name')}><TextInput value={name} maxLength={80} autoComplete="off" onChange={(event) => setName(event.target.value)} /></Labelled>
        <Labelled label={t('Mobile number')}><TextInput type="tel" value={phone} maxLength={16} autoComplete="off" onChange={(event) => setPhone(event.target.value)} className="num" /></Labelled>
        <Labelled label={t('Role')} hint={t('Supervisors and storekeepers never see rates, wages or cash.')}><Select value={role} onChange={(event) => setRole(event.target.value as Role)}>{ROLES.map((item) => <option key={item} value={item}>{t(ROLE[item])}</option>)}</Select></Labelled>
        {needsSite && sites.length > 0 && (
          <Labelled label={t('Site')}>
            <Select value={siteId} onChange={(event) => setSiteId(event.target.value)}>
              {sites.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </Select>
          </Labelled>
        )}
        {errDetails && <Warning>{errDetails}</Warning>}
      </div>
    </Overlay>
  );
}

const NONE: string[] = [];

function EnrolPhone({ user, onClose }: { user: UserRow; onClose: () => void }) {
  const { t, locale } = useT();
  const errorText = useErrorText();
  const create = useAction<Enrolment>(NONE);
  const [expired, setExpired] = useState(false);
  const rawPayload = (create.data as { enrol_url?: string; enrolment?: { qr_payload?: string } } | undefined);
  const enrolCode = rawPayload?.enrolment?.qr_payload ?? null;
  const link = safeHref(rawPayload?.enrol_url ?? (enrolCode ? `/enrol?code=${encodeURIComponent(enrolCode)}` : undefined));
  const expiresAt = create.data?.expires_at;
  useEffect(() => {
    if (!expiresAt) return;
    setExpired(false);
    const timer = setTimeout(() => setExpired(true), Math.max(0, Date.parse(expiresAt) - Date.now()));
    return () => clearTimeout(timer);
  }, [expiresAt]);
  return (
    <Overlay kind="modal" title={t('Enrol phone for {name}', { name: user.name })} onClose={onClose}
      footer={<Button look="primary" pending={create.isPending} onClick={() => create.mutate({ path: `/users/${encodeURIComponent(user.id)}/enrolment` })}>{create.data ? t('Make a new code') : t('Show code')}</Button>}>
      <div className="grid min-h-72 place-content-center justify-items-center gap-4 text-center text-sm">
        {!create.data && <p className="max-w-sm">{t('Show this code only to {name}. Whoever scans it is signed in as them.', { name: user.name })}</p>}
        {link && !expired && (
          <>
            <span className="rounded-2xl bg-white p-4 shadow-sm ring-1 ring-stone-200">
              <QRCodeSVG value={new URL(link, window.location.origin).href} size={200} level="M" title={t('Enrolment code')} />
            </span>
            {enrolCode && (
              <div className="w-full max-w-sm rounded-xl bg-stone-100 px-3 py-2 text-xs text-stone-800">
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-stone-500">Enrolment code</span>
                <code className="mt-0.5 block break-all font-mono text-sm font-semibold text-[#E85D4A]">{enrolCode}</code>
              </div>
            )}
            <a
              href={link}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center rounded-full bg-[#E85D4A] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#D94E3B]"
            >
              Open enrolment link to set 6-digit PIN
            </a>
            <p className="text-xs text-stone-500">{t('Scan with the phone camera. Valid until {time}.', { time: formatDateTime(expiresAt, locale) ?? '' })}</p>
          </>
        )}
        {expired && <p role="status">{t('This code has expired.')}</p>}
        {create.error && (
          <Warning>
            {(create.error as { message?: string })?.message || errorText(create.error)}
          </Warning>
        )}
      </div>
    </Overlay>
  );
}
