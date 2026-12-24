'use client';

import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';
import { FieldFrame } from '@/components/voice/FieldFrame';
import { CameraIcon, CheckIcon, MaterialIcon, MicIcon, RepeatIcon, SignOutIcon, TrashIcon } from '@/components/voice/icons';
import { STATUS_VIEW, SyncStrip } from '@/components/voice/SyncStrip';
import { playPrompt } from '@/lib/audio/prompts';
import { fieldNumber, fieldText, fieldTime, type FieldKey } from '@/lib/field/strings';
import { useFieldSession } from '@/lib/field/session';
import { acknowledgeExpired, countExpiredUnsent, deleteDraft, queueDraft, type Draft } from '@/lib/offline/db';
import { AWAITING_CONFIRMATION, signOut } from '@/lib/offline/sync';

export default function DraftsPage() {
  return <FieldFrame back="/field"><Drafts /></FieldFrame>;
}

function Drafts() {
  const { drafts, draftsLoaded, locale, context, preferences } = useFieldSession();
  const [expired, setExpired] = useState(0);
  const [asking, setAsking] = useState<Draft | null>(null);
  const [unsynced, setUnsynced] = useState<number | null>(null);
  const [message, setMessage] = useState<FieldKey | null>(null);
  const ownerId = context?.user_id ?? '';

  useEffect(() => {
    if (!ownerId) return;
    void countExpiredUnsent(ownerId).then(setExpired).catch(() => undefined);
  }, [ownerId, drafts]);

  const act = (work: () => Promise<unknown>): void => {
    setMessage(null);
    void work().catch(() => setMessage('notSaved'));
  };
  const leave = async (warned: boolean): Promise<void> => {
    try {
      const result = await signOut(ownerId, { warned });
      if (result.signedOut) window.location.assign('/login');
      else {
        setUnsynced(result.unsynced);
        void playPrompt('unsynced_before_sign_out', locale, { rate: preferences.voice_speed });
      }
    } catch {
      setMessage('notSent');
    }
  };

  const newest = [...drafts].reverse();
  return (
    <div className="flex flex-1 flex-col gap-4 py-4">
      <h1 className="text-3xl font-semibold">{fieldText('entries', locale)}</h1>
      <SyncStrip drafts={drafts} locale={locale} />
      {expired > 0 && (
        <div role="alert" className="rounded-3xl bg-amber/15 p-4 text-lg text-amber">
          <p><span className="num">{expired}</span> {fieldText('expired', locale)}</p>
          <button type="button" className="mt-3 min-h-14 rounded-2xl bg-amber px-6 font-semibold text-obsidian" onClick={() => act(async () => { await acknowledgeExpired(ownerId); setExpired(0); })}>{fieldText('understood', locale)}</button>
        </div>
      )}
      <p role="alert" className="text-lg text-amber empty:hidden">{message && fieldText(message, locale)}</p>
      <ul className="flex-1 space-y-3">
        {draftsLoaded && newest.length === 0 && <li className="rounded-3xl bg-obsidian-2 p-6 text-center text-xl text-white/85">{fieldText('noEntries', locale)}</li>}
        {newest.map((draft) => <DraftRow key={draft.id} draft={draft} onDelete={() => setAsking(draft)} onSend={() => act(() => queueDraft(draft.id))} />)}
      </ul>
      <button type="button" onClick={() => void leave(false)} className="flex min-h-16 items-center justify-center gap-3 rounded-3xl border border-white/20 text-xl">
        <SignOutIcon className="text-3xl" />{fieldText('signOut', locale)}
      </button>
      {asking && (
        <Confirm text={fieldText('deleteAsk', locale)} yes={fieldText('delete', locale)} no={fieldText('keep', locale)} onNo={() => setAsking(null)}
          onYes={() => { const { id } = asking; setAsking(null); act(() => deleteDraft(id)); }} />
      )}
      {unsynced !== null && (
        <Confirm text={`${unsynced} ${fieldText('unsyncedWarning', locale)}`} yes={fieldText('signOutAnyway', locale)} no={fieldText('back', locale)} onNo={() => setUnsynced(null)} onYes={() => void leave(true)} />
      )}
    </div>
  );
}

function DraftRow({ draft, onDelete, onSend }: { draft: Draft; onDelete: () => void; onSend: () => void }) {
  const { locale, context } = useFieldSession();
  const { key, Icon, tone } = STATUS_VIEW[draft.status];
  const material = draft.kind === 'STRUCTURED' ? context?.materials.find((m) => m.id === draft.fields.material_id) : undefined;
  const waitsForYes = draft.problem?.code === AWAITING_CONFIRMATION || (draft.kind === 'STRUCTURED' && draft.status === 'SAVED_ON_PHONE');
  const canSend = !waitsForYes && !draft.server_ref && (draft.status === 'SAVED_ON_PHONE' || draft.status === 'NEEDS_ATTENTION');
  return (
    <li className="rounded-3xl bg-obsidian-2 p-4">
      <div className="flex items-center gap-4">
        <span className="grid size-16 shrink-0 place-items-center rounded-2xl bg-white/8 text-4xl">
          {draft.kind === 'STRUCTURED' ? <MaterialIcon name={material?.icon ?? 'box'} /> : draft.attachments.some((a) => a.role === 'photo') ? <CameraIcon /> : <MicIcon />}
        </span>
        <div className="min-w-0 flex-1">
          {draft.kind === 'STRUCTURED' && draft.fields.quantity !== undefined && (
            <p className="truncate text-xl font-semibold"><span className="num">{fieldNumber(draft.fields.quantity, locale)}</span> {material?.unit_label[locale] ?? draft.fields.unit_code} {material?.label[locale] ?? draft.fields.material_label}</p>
          )}
          <p className="num text-lg text-white/85">{fieldTime(draft.created_at, locale)}</p>
          <p className={`flex items-center gap-2 text-lg ${tone}`}><Icon className="shrink-0 text-2xl" />{fieldText(key, locale)}</p>
        </div>
      </div>
      {draft.status !== 'RECORDED_CENTRALLY' && draft.status !== 'WAITING_TO_SYNC' && (
        <div className="mt-3 grid grid-cols-2 gap-3 text-lg font-medium">
          {waitsForYes && <Link href={`/field?draft=${encodeURIComponent(draft.id)}`} className="flex min-h-14 items-center justify-center gap-2 rounded-2xl bg-emerald text-obsidian"><CheckIcon className="text-2xl" />{fieldText('check', locale)}</Link>}
          {canSend && <button type="button" onClick={onSend} className="flex min-h-14 items-center justify-center gap-2 rounded-2xl bg-white/14"><RepeatIcon className="text-2xl" />{fieldText('sendAgain', locale)}</button>}
          <button type="button" onClick={onDelete} className="flex min-h-14 items-center justify-center gap-2 rounded-2xl border border-white/20"><TrashIcon className="text-2xl" />{fieldText('delete', locale)}</button>
        </div>
      )}
    </li>
  );
}

function Confirm({ text, yes, no, onYes, onNo }: { text: string; yes: string; no: string; onYes: () => void; onNo: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  return (
    <dialog ref={dialog} onCancel={onNo} className="overlay modal m-auto w-[min(92vw,24rem)] rounded-[28px] bg-obsidian-2 p-6 text-white">
      <p className="text-xl leading-relaxed">{text}</p>
      <div className="mt-5 grid gap-3 text-xl font-semibold">
        <button type="button" onClick={onNo} className="min-h-16 rounded-3xl bg-white text-obsidian">{no}</button>
        <button type="button" onClick={onYes} className="min-h-16 rounded-3xl border border-crimson text-red-300">{yes}</button>
      </div>
    </dialog>
  );
}
