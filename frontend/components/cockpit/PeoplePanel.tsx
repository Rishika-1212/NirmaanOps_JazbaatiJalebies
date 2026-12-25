'use client';

import { apiRequest } from '@/lib/api/client';
import { Check, Copy, QrCode, UserPlus } from 'lucide-react';
import { QRCodeSVG } from 'qrcode.react';
import { useEffect, useState } from 'react';
import { ApiError, safeHref } from '@/lib/api/client';
import { useAction, useApi } from '@/lib/api/hooks';
import type { Enrolment, Role, UserRow } from '@/lib/api/types';
import { formatDateTime } from '@/lib/format';
import { useCockpit, useErrorText, useT } from './context';
import { ROLE } from './labels';
import { Button, DataTable, Labelled, Loaded, Overlay, Panel, Select, StatusPill, TextInput, Warning } from './ui_compat';

const TOPICS = ['users', 'audit'];
const ROLES = Object.keys(ROLE) as Role[];

const BACKEND_ROLE: Record<string, string> = { PM: 'PROJECT_MANAGER', SITE_ENGINEER: 'ENGINEER', STORE_KEEPER: 'STOREKEEPER' };
const apiRole = (r: Role): string => BACKEND_ROLE[r] ?? r;

function normalizeUser(raw: UserRow | Record<string, unknown>): UserRow {
  const rec = raw as Record<string, unknown>;
  const rawRole = String(rec.role ?? 'SUPERVISOR').toUpperCase();
  const mapped = rawRole === 'PROJECT_MANAGER' ? 'PM' : rawRole === 'SITE_ENGINEER' ? 'ENGINEER' : rawRole === 'STORE_KEEPER' ? 'STOREKEEPER' : rawRole;
  const role: Role = ROLES.includes(mapped as Role) ? (mapped as Role) : 'SUPERVISOR';
  const phoneStr = typeof rec.phone === 'string' ? rec.phone : null;
  const phoneLast4 = rec.phone_last4 != null
    ? String(rec.phone_last4)
    : (phoneStr && phoneStr.length >= 4 ? phoneStr.slice(-4) : null);
  const statusUpper = String(rec.status ?? '').toUpperCase();
  const phoneEnrolled =
    typeof rec.phone_enrolled === 'boolean'
      ? rec.phone_enrolled
      : Boolean(rec.enrolled_at) || statusUpper === 'ACTIVE';
  return {
    id: String(rec.id ?? ''),
    name: String(rec.name ?? rec.full_name ?? 'User'),
    role,
    phone_last4: phoneLast4,
    site_names: Array.isArray(rec.site_names) ? rec.site_names.map(String) : [],
    enrolled_at: rec.enrolled_at ? String(rec.enrolled_at) : null,
    phone_enrolled: phoneEnrolled,
    active: typeof rec.active === 'boolean' ? rec.active : !['DISABLED', 'REVOKED', 'SUSPENDED', 'INACTIVE'].includes(statusUpper),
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
          { key: 'sites', header: t('Sites'), render: (row) => row.site_names.join(', ') || (row.role === 'OWNER' || row.role === 'ACCOUNTANT' ? t('All sites') : '–') },
          { key: 'enrolled', header: t('Phone enrolled'), render: (row) => {
            const isEnrolled = Boolean(row.phone_enrolled || row.enrolled_at);
            return isEnrolled ? (
              <span className="flex flex-col items-start gap-0.5">
                <StatusPill tone="good">{t('Enrolled')}</StatusPill>
                {row.enrolled_at && <span className="num text-[11px] opacity-70">{formatDateTime(row.enrolled_at, locale)}</span>}
              </span>
            ) : <StatusPill tone="warn">{t('Not yet')}</StatusPill>;
          } },
          ...(canManage ? [{ key: 'action', header: t('Action'), render: (row: UserRow) => {
            const isEnrolled = Boolean(row.phone_enrolled || row.enrolled_at);
            const isField = row.role === 'SUPERVISOR' || row.role === 'STOREKEEPER';
            return (
              <Button small disabled={!row.active} onClick={() => setEnrolling(row)}>
                <QrCode size={14} />
                {isEnrolled ? t(isField ? 'Reset PIN' : 'Re-enrol') : t('Enrol phone')}
              </Button>
            );
          } }] : []),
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
      footer={<><Button onClick={onClose}>{t('Cancel')}</Button><Button look="primary" disabled={!name.trim() || digits.length !== 10} pending={add.isPending} onClick={() => add.mutate({ path: '/users', body: { full_name: name.trim(), phone: `+91${digits}`, role: apiRole(role), ...(needsSite && siteId ? { site_scope_ids: [siteId] } : {}) } }, { onSuccess: () => { notify('ok', t('Person added.')); onClose(); } })}>{t('Add')}</Button></>}>
      <div className="space-y-4">
        <Labelled label={t('Name')}><TextInput value={name} maxLength={80} autoComplete="off" onChange={(event) => setName(event.target.value)} /></Labelled>
        <Labelled label={t('Mobile number')}><TextInput type="text" inputMode="tel" name="nirmaan_member_contact" value={phone} maxLength={16} autoComplete="one-time-code" autoCorrect="off" autoCapitalize="none" spellCheck={false} data-lpignore="true" data-form-type="other" onChange={(event) => setPhone(event.target.value.replace(/[^\d+\s-]/g, '').slice(0, 16))} className="num" /></Labelled>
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

function EnrolPhone({ user, onClose }: { user: UserRow; onClose: () => void }) {
  const { t, locale } = useT();
  const errorText = useErrorText();
  const create = useAction<Enrolment>(TOPICS);
  const [expired, setExpired] = useState(false);
  const [copied, setCopied] = useState(false);
  const rawPayload = create.data as { enrol_url?: string; enrolment?: { qr_payload?: string; expires_at?: string } } | undefined;
  const enrolCode = rawPayload?.enrolment?.qr_payload ?? null;
  const isFieldRole = user.role === 'SUPERVISOR' || user.role === 'STOREKEEPER';
  const roleHint = isFieldRole ? 'FIELD' : 'COCKPIT';
  const link = safeHref(
    rawPayload?.enrol_url ??
      (enrolCode ? `/enrol?code=${encodeURIComponent(enrolCode)}&role=${roleHint}` : undefined),
  );
  const expiresAt = create.data?.expires_at ?? rawPayload?.enrolment?.expires_at;
  const alreadyEnrolled = Boolean(user.phone_enrolled || user.enrolled_at);

  useEffect(() => {
    if (!expiresAt) return;
    setExpired(false);
    const timer = setTimeout(() => setExpired(true), Math.max(0, Date.parse(expiresAt) - Date.now()));
    return () => clearTimeout(timer);
  }, [expiresAt]);

  const copyCode = async () => {
    if (!enrolCode) return;
    try {
      await navigator.clipboard.writeText(enrolCode);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  };

  const errorMessage = (() => {
    const err = create.error;
    if (!err) return null;
    if (err instanceof ApiError && err.status === 409) {
      return err.code === 'CANNOT_RESET_SELF'
        ? t('Another Owner must reset your own access.')
        : err.message || t('This account is already enrolled. Another Owner can reset access if a new PIN is needed.');
    }
    return (err as { message?: string })?.message || errorText(err);
  })();

  return (
    <Overlay
      kind="modal"
      title={t(alreadyEnrolled ? 'Reset access for {name}' : 'Enrol phone for {name}', { name: user.name })}
      onClose={onClose}
      footer={
        <Button
          look="primary"
          pending={create.isPending}
          onClick={() => create.mutate({ path: `/users/${encodeURIComponent(user.id)}/enrolment` })}
        >
          {create.data ? t('Make a new code') : alreadyEnrolled ? t(isFieldRole ? 'Reset PIN & show code' : 'Reset access & show code') : t('Show code')}
        </Button>
      }
    >
      <div className="grid min-h-72 place-content-center justify-items-center gap-4 text-center text-sm">
        {!create.data && (
          <p className="max-w-sm">
            {alreadyEnrolled
              ? t(isFieldRole
                ? 'PINs are one-way hashed and cannot be viewed. Issuing a new code signs {name} out everywhere so they can set a new 6-digit PIN.'
                : 'Passwords are one-way hashed and cannot be viewed. Issuing a new code signs {name} out everywhere so they can set a new password.', { name: user.name })
              : t('Show this code only to {name}. Whoever scans it is signed in as them.', { name: user.name })}
          </p>
        )}
        {link && !expired && (
          <>
            <span className="rounded-2xl bg-white p-4 shadow-sm ring-1 ring-stone-200">
              <QRCodeSVG value={new URL(link, window.location.origin).href} size={200} level="M" title={t('Enrolment code')} />
            </span>
            {enrolCode && (
              <div className="w-full max-w-sm rounded-xl bg-stone-100 px-3 py-2 text-xs text-stone-800">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[10px] font-semibold uppercase tracking-wider text-stone-500">Enrolment code</span>
                  <button
                    type="button"
                    onClick={() => void copyCode()}
                    className="inline-flex items-center gap-1 rounded-full bg-white px-2 py-0.5 text-[11px] font-medium text-stone-700 shadow-xs hover:bg-stone-50"
                  >
                    {copied ? <Check size={12} className="text-emerald" /> : <Copy size={12} />}
                    {copied ? 'Copied' : 'Copy'}
                  </button>
                </div>
                <code className="mt-1 block break-all font-mono text-xs font-semibold text-[#E85D4A]">{enrolCode}</code>
              </div>
            )}
            <a
              href={link}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center rounded-full bg-[#E85D4A] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#D94E3B]"
            >
              {isFieldRole
                ? 'Open enrolment link to set 6-digit PIN'
                : 'Open enrolment link to set 12+ char password'}
            </a>
            {expiresAt && (
              <p className="text-xs text-stone-500">
                {t('Scan with the phone camera. Valid until {time}.', { time: formatDateTime(expiresAt, locale) ?? '' })}
              </p>
            )}
          </>
        )}
        {expired && <p role="status">{t('This code has expired.')}</p>}
        {errorMessage && <Warning>{errorMessage}</Warning>}
      </div>
    </Overlay>
  );
}
