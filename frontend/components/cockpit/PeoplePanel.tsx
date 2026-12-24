'use client';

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

export function PeoplePanel({ canManage }: { canManage: boolean }) {
  const { t, locale } = useT();
  const query = useApi<UserRow[]>('users', '/users');
  const [adding, setAdding] = useState(false);
  const [enrolling, setEnrolling] = useState<UserRow | null>(null);
  return (
    <Panel title={t('People')} height={620} action={canManage && <Button small look="light" onClick={() => setAdding(true)}><UserPlus size={15} />{t('Add person')}</Button>}>
      <Loaded query={query}>
        {(rows) => <DataTable<UserRow> caption={t('People')} rows={rows} rowKey={(row) => row.id} empty={t('No people have been added.')} columns={[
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
  const digits = phone.replace(/\D/g, '').slice(-10);
  return (
    <Overlay kind="modal" title={t('Add person')} onClose={onClose}
      footer={<><Button onClick={onClose}>{t('Cancel')}</Button><Button look="primary" disabled={!name.trim() || digits.length !== 10} pending={add.isPending} onClick={() => add.mutate({ path: '/users', body: { name: name.trim(), phone: `+91${digits}`, role } }, { onSuccess: () => { notify('ok', t('Person added.')); onClose(); } })}>{t('Add')}</Button></>}>
      <div className="space-y-4">
        <Labelled label={t('Name')}><TextInput value={name} maxLength={80} autoComplete="off" onChange={(event) => setName(event.target.value)} /></Labelled>
        <Labelled label={t('Mobile number')}><TextInput type="tel" value={phone} maxLength={16} autoComplete="off" onChange={(event) => setPhone(event.target.value)} className="num" /></Labelled>
        <Labelled label={t('Role')} hint={t('Supervisors and storekeepers never see rates, wages or cash.')}><Select value={role} onChange={(event) => setRole(event.target.value as Role)}>{ROLES.map((item) => <option key={item} value={item}>{t(ROLE[item])}</option>)}</Select></Labelled>
        {add.error && <Warning>{errorText(add.error)}</Warning>}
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
  const link = safeHref(create.data?.enrol_url);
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
        {link && !expired && <><span className="rounded-2xl bg-white p-4"><QRCodeSVG value={new URL(link, window.location.origin).href} size={220} level="M" title={t('Enrolment code')} /></span><p>{t('Scan with the phone camera. Valid until {time}.', { time: formatDateTime(expiresAt, locale) ?? '' })}</p></>}
        {expired && <p role="status">{t('This code has expired.')}</p>}
        {create.error && <Warning>{errorText(create.error)}</Warning>}
      </div>
    </Overlay>
  );
}
