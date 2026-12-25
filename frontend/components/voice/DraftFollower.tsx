'use client';

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { ApiError, apiRequest } from '@/lib/api/client';
import type { Locale, ServerDraft } from '@/lib/api/types';
import { announceCommitted, playPrompt, stopPlayback } from '@/lib/audio/prompts';
import { fieldNumber, fieldText } from '@/lib/field/strings';
import { useFieldSession } from '@/lib/field/session';
import { confirmDraft, deleteDraft, newId, queueDraft, type Draft, type StructuredDraft } from '@/lib/offline/db';
import { applyServerDraft, AWAITING_CONFIRMATION } from '@/lib/offline/sync';
import { AlertIcon, CameraIcon, CheckIcon, CloudUpIcon, OfficeIcon, PlusIcon, RepeatIcon } from './icons';
import { ReadBackCard, type ReadBackItem } from './ReadBackCard';

export interface DraftFollowerProps {
  draft: Draft;
  /** Start another voice entry. */
  onSpeak: () => void;
  onPhoto: () => void;
  onClose: () => void;
}

/** Takes one draft from "saved on phone" to an answer the server has recorded. */
export function DraftFollower({ draft, onSpeak, onPhoto, onClose }: DraftFollowerProps) {
  if (draft.kind === 'STRUCTURED' && draft.status === 'SAVED_ON_PHONE') {
    return <LocalReadBack draft={draft} onClose={onClose} />;
  }
  if (draft.status === 'NEEDS_ATTENTION' && draft.problem?.code === AWAITING_CONFIRMATION && draft.server_ref) {
    return <ServerReadBack draft={draft} serverRef={draft.server_ref} onSpeak={onSpeak} />;
  }
  return <Outcome draft={draft} onSpeak={onSpeak} onPhoto={onPhoto} onClose={onClose} />;
}

/* -------------------------------------------------------------------------- */

function localSentence(draft: StructuredDraft, unit: string, locale: Locale): string {
  const { quantity, material_label: material, pack_quantity: pack, pack_unit: packUnit, vendor_label: vendor } = draft.fields;
  const amount = quantity === undefined ? '' : fieldNumber(quantity, locale);
  const packText = pack !== undefined && packUnit ? `${fieldNumber(pack, locale)} ${packUnit}` : null;
  const parts = [`${material ?? ''}, ${amount} ${unit} ${fieldText('received', locale)}.`];
  if (packText) parts.push({ mr: `एका नगात ${packText}.`, hi: `एक नग में ${packText}।`, en: `${packText} each.` }[locale]);
  if (vendor) parts.push({ mr: `विक्रेता ${vendor}.`, hi: `विक्रेता ${vendor}।`, en: `From ${vendor}.` }[locale]);
  parts.push(fieldText('isThisRight', locale));
  return parts.join(' ');
}

function LocalReadBack({ draft, onClose }: { draft: StructuredDraft; onClose: () => void }) {
  const { locale, preferences, context } = useFieldSession();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const material = context?.materials.find((item) => item.id === draft.fields.material_id);
  const unit = material?.unit_label[locale] ?? draft.fields.unit_code ?? '';
  const item: ReadBackItem = {
    icon: material?.icon ?? 'box',
    title: material?.label[locale] ?? draft.fields.material_label ?? '',
    quantity: draft.fields.quantity ?? null,
    unitLabel: unit,
    packQuantity: draft.fields.pack_quantity ?? null,
    packUnit: draft.fields.pack_unit ?? null,
    vendorLabel: draft.fields.vendor_label ?? null,
    siteLabel: context?.site?.name ?? null,
    text: localSentence(draft, unit, locale),
    audioUrl: null,
  };
  const run = async (work: () => Promise<unknown>): Promise<void> => {
    setBusy(true);
    setMessage(null);
    try {
      await work();
    } catch {
      setMessage(fieldText('notSaved', locale));
      setBusy(false);
    }
  };
  return (
    <ReadBackCard
      key={`${draft.idempotency_key}:${locale}`}
      item={item} locale={locale} voiceSpeed={preferences.voice_speed} autoSpeak={preferences.auto_speak}
      busy={busy} message={message}
      onYes={(doneAt) => void run(async () => {
        await confirmDraft(draft.id, { readback_done_at: doneAt, confirmed_at: Date.now() });
        await queueDraft(draft.id);
      })}
      onNo={() => void run(async () => {
        await deleteDraft(draft.id);
        onClose();
      })}
    />
  );
}

/* -------------------------------------------------------------------------- */

function ServerReadBack({ draft, serverRef, onSpeak }: { draft: Draft; serverRef: string; onSpeak: () => void }) {
  const { locale, preferences } = useFieldSession();
  const client = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const answerKey = useRef<{ for: string; key: string } | null>(null);
  const path = `/field/drafts/${encodeURIComponent(serverRef)}`;

  const query = useQuery({
    queryKey: ['field_drafts', serverRef],
    queryFn: async ({ signal }) => {
      const server = await apiRequest<ServerDraft>(path, { signal });
      // It may have been settled elsewhere, for example by the site engineer.
      if (server.state !== 'AWAITING_CONFIRMATION') await applyServerDraft(draft.id, server);
      return server;
    },
  });

  const reply = async (answer: 'YES' | 'NO', version: number, doneAt: number): Promise<void> => {
    setBusy(true);
    setMessage(null);
    const purpose = `${answer}:${version}`;
    if (answerKey.current?.for !== purpose) answerKey.current = { for: purpose, key: newId() };
    try {
      const server = await apiRequest<ServerDraft>(`${path}/answer`, {
        method: 'POST',
        idempotencyKey: answerKey.current.key,
        body: {
          answer,
          expected_version: version,
          readback_done_at: new Date(doneAt).toISOString(),
          confirmed_at: new Date().toISOString(),
        },
      });
      if (answer === 'NO') {
        await deleteDraft(draft.id);
        onSpeak();
        return;
      }
      await applyServerDraft(draft.id, server);
    } catch (error) {
      const changed = error instanceof ApiError && error.status === 409;
      setMessage(fieldText(changed ? 'changed' : 'notSent', locale));
      if (changed) await client.invalidateQueries({ queryKey: ['field_drafts', serverRef] });
    }
    setBusy(false);
  };

  const proposal = query.data?.proposal;
  if (query.isPending) return <Notice tone="working" text={fieldText('working', locale)} />;
  if (!proposal) {
    return (
      <Notice tone="attention" text={fieldText('notSent', locale)}>
        <Action Icon={RepeatIcon} label={fieldText('repeat', locale)} onClick={() => void query.refetch()} />
      </Notice>
    );
  }
  return (
    <ReadBackCard
      key={`${serverRef}:${proposal.version}`}
      item={{
        icon: proposal.icon, title: proposal.title, quantity: proposal.quantity, unitLabel: proposal.unit_label,
        packQuantity: proposal.pack_quantity, packUnit: proposal.pack_unit, vendorLabel: proposal.vendor_label,
        siteLabel: proposal.site_label, text: proposal.readback_text, audioUrl: proposal.readback_audio_url,
      }}
      locale={locale} voiceSpeed={preferences.voice_speed} autoSpeak={preferences.auto_speak}
      busy={busy} message={message}
      onYes={(doneAt) => void reply('YES', proposal.version, doneAt)}
      onNo={(doneAt) => void reply('NO', proposal.version, doneAt)}
    />
  );
}

/* -------------------------------------------------------------------------- */

function Outcome({ draft, onSpeak, onPhoto, onClose }: DraftFollowerProps) {
  const { locale, online, preferences } = useFieldSession();
  const spoken = useRef<string | null>(null);
  const { voice_speed: rate, hands_free: handsFree } = preferences;
  const committed = draft.status === 'RECORDED_CENTRALLY';
  const attention = draft.status === 'NEEDS_ATTENTION';
  const held = !committed && !attention && (!online || draft.attempt_count > 0);
  const state = committed ? 'committed' : attention ? 'attention' : held ? 'held' : 'working';

  const announce = useCallback(async (): Promise<void> => {
    if (state === 'working') return;
    const outcome = state === 'committed'
      // The draft reaches this status only from a server answer of COMMITTED.
      ? await announceCommitted({ state: 'COMMITTED' }, locale, { rate })
      : await playPrompt(state === 'attention' ? 'needs_attention' : 'saved_on_phone', locale, { rate });
    if (state !== 'committed' || outcome.completedAt === null) return;
    const next = await playPrompt('what_next', locale, { rate });
    if (handsFree && next.completedAt !== null) onSpeak();
  }, [state, locale, rate, handsFree, onSpeak]);

  useEffect(() => {
    if (spoken.current === state) return;
    // Deferred one tick so React's development double-mount speaks once.
    const timer = window.setTimeout(() => {
      spoken.current = state;
      void announce();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [state, announce]);
  useEffect(() => stopPlayback, []);

  if (state === 'working') return <Notice tone="working" text={fieldText('working', locale)} />;

  const text = committed
    ? fieldText('recordedCentrally', locale)
    : attention
      ? fieldText(draft.problem?.code === 'not_understood' ? 'notUnderstood' : 'needsAttention', locale)
      : fieldText('savedOnPhone', locale);
  return (
    <Notice tone={committed ? 'done' : attention ? 'attention' : 'held'} text={text}>
      {!attention && <p className="col-span-2 pt-2 text-center text-2xl font-semibold">{fieldText('whatNext', locale)}</p>}
      <Action Icon={PlusIcon} label={fieldText(attention ? 'speakAgain' : 'addMore', locale)} onClick={onSpeak} />
      <Action Icon={CameraIcon} label={fieldText('photo', locale)} onClick={onPhoto} />
      <Action Icon={RepeatIcon} label={fieldText('repeat', locale)} onClick={() => void announce()} />
      <Action Icon={CheckIcon} label={fieldText('close', locale)} onClick={onClose} />
    </Notice>
  );
}

const TONES = {
  working: { Icon: CloudUpIcon, tone: 'text-white', motion: 'animate-breathe' },
  held: { Icon: CloudUpIcon, tone: 'text-amber', motion: '' },
  attention: { Icon: AlertIcon, tone: 'text-amber', motion: '' },
  done: { Icon: OfficeIcon, tone: 'text-emerald', motion: '' },
} as const;

function Notice({ tone, text, children }: { tone: keyof typeof TONES; text: string; children?: ReactNode }) {
  const { Icon, tone: colour, motion } = TONES[tone];
  return (
    <section className="w-full">
      <div role="status" className="grid min-h-52 place-content-center justify-items-center gap-4 rounded-[28px] border border-white/10 bg-obsidian-2 p-6 text-center">
        <Icon className={`text-7xl ${colour} ${motion}`} />
        <p className="text-2xl font-semibold">{text}</p>
      </div>
      {children && <div className="mt-4 grid grid-cols-2 gap-3">{children}</div>}
    </section>
  );
}

function Action({ Icon, label, onClick }: { Icon: typeof AlertIcon; label: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} className="grid min-h-28 place-items-center gap-1 rounded-3xl bg-white/10 p-3 text-xl font-medium">
      <Icon className="text-4xl" />{label}
    </button>
  );
}
