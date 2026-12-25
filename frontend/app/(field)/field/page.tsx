'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { Suspense, useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { DraftFollower } from '@/components/voice/DraftFollower';
import { FieldFrame } from '@/components/voice/FieldFrame';
import { IconKeypad, type KeypadEntry } from '@/components/voice/IconKeypad';
import { CameraIcon, KeypadIcon, PhoneIcon } from '@/components/voice/icons';
import { SyncStrip } from '@/components/voice/SyncStrip';
import { VoiceOrb } from '@/components/voice/VoiceOrb';
import { getPlaybackAnalyser, getPlaybackState, getServerPlaybackState, playPrompt, subscribePlayback } from '@/lib/audio/prompts';
import { RecorderError, startRecording, type RecordingHandle } from '@/lib/audio/recorder';
import { fieldText, type FieldKey } from '@/lib/field/strings';
import { useFieldSession } from '@/lib/field/session';
import { vadToRms } from '@/lib/voice/vad';
import { createDraft, OfflineStoreError, queueDraft } from '@/lib/offline/db';

export default function FieldPage() {
  return (
    <FieldFrame>
      <Suspense fallback={null}><FieldHome /></Suspense>
    </FieldFrame>
  );
}

function FieldHome() {
  const { context, locale, preferences, drafts } = useFieldSession();
  const router = useRouter();
  const params = useSearchParams();
  const [draftId, setDraftId] = useState<string | null>(null);
  const [mode, setMode] = useState<'voice' | 'keypad'>('voice');
  const [recording, setRecording] = useState<RecordingHandle | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<FieldKey | null>(null);
  const attempt = useRef<AbortController | null>(null);
  const playback = useSyncExternalStore(subscribePlayback, getPlaybackState, getServerPlaybackState);

  const linked = params.get('draft');
  useEffect(() => {
    if (linked) setDraftId(linked);
  }, [linked]);
  useEffect(() => () => attempt.current?.abort(), []);

  const { voice_speed: rate, vad_threshold: vad } = preferences;
  const siteId = context?.site?.id ?? null;
  const ownerId = context?.user_id ?? '';

  const close = useCallback(() => {
    setDraftId(null);
    setMessage(null);
    setMode('voice');
    if (linked) router.replace('/field');
  }, [linked, router]);

  /** Runs inside the tap: `startRecording` unlocks audio before its first await. */
  const speak = useCallback(async () => {
    if (attempt.current) return;
    const controller = new AbortController();
    attempt.current = controller;
    close();
    try {
      const handle = await startRecording({ minSpeechRms: vadToRms(vad), signal: controller.signal });
      if (!handle) return;
      setRecording(handle);
      const result = await handle.result;
      setRecording(null);
      if (!result) return;
      if (result.stopReason === 'no_speech' && result.speechDetected === false) {
        setMessage('notHeard');
        void playPrompt('not_heard', locale, { rate });
        return;
      }
      setBusy(true);
      const draft = await createDraft({
        kind: 'RAW', owner_id: ownerId, locale, site_id: siteId,
        attachments: [{ role: 'audio', blob: result.blob, captured_at: result.capturedAt, duration_ms: result.durationMs }],
      });
      setDraftId(draft.id);
      await queueDraft(draft.id);
    } catch (error) {
      setRecording(null);
      if (error instanceof RecorderError && error.code === 'empty_recording') {
        setMessage('notHeard');
        void playPrompt('not_heard', locale, { rate });
      } else if (error instanceof RecorderError) {
        setMessage('micOff');
        void playPrompt('microphone_off', locale, { rate });
      } else {
        setMessage(error instanceof OfflineStoreError && error.code === 'quota_exceeded' ? 'storageFull' : 'notSaved');
      }
    } finally {
      attempt.current = null;
      setBusy(false);
    }
  }, [close, locale, ownerId, rate, siteId, vad]);

  const submitKeypad = async (entry: KeypadEntry): Promise<void> => {
    setBusy(true);
    setMessage(null);
    try {
      const draft = await createDraft({
        kind: 'STRUCTURED', owner_id: ownerId, locale, site_id: siteId,
        fields: {
          event_type: 'MATERIAL_RECEIVED',
          ...(siteId ? { site_id: siteId } : {}),
          material_id: entry.material.id,
          material_label: entry.material.label[locale],
          quantity: entry.quantity,
          unit_code: entry.material.unit_code,
          ...(entry.material.pack_quantity !== null && entry.material.pack_unit
            ? { pack_quantity: entry.material.pack_quantity, pack_unit: entry.material.pack_unit } : {}),
          ...(entry.vendor ? { vendor_id: entry.vendor.id, vendor_label: entry.vendor.name } : {}),
        },
      });
      setDraftId(draft.id);
      setMode('voice');
    } catch (error) {
      setMessage(error instanceof OfflineStoreError && error.code === 'quota_exceeded' ? 'storageFull' : 'notSaved');
    } finally {
      setBusy(false);
    }
  };

  const draft = draftId ? drafts.find((item) => item.id === draftId) : undefined;
  if (draft) {
    return (
      <div className="flex flex-1 flex-col justify-center py-5">
        <DraftFollower key={draft.id} draft={draft} onSpeak={speak} onPhoto={() => router.push('/field/capture')} onClose={close} />
      </div>
    );
  }
  if (mode === 'keypad') {
    return (
      <div className="flex-1 py-5">
        <IconKeypad materials={context?.materials ?? []} vendors={context?.vendors ?? []} locale={locale} busy={busy} onDone={(entry) => void submitKeypad(entry)} onCancel={close} />
        <p role="alert" className="min-h-8 pt-2 text-lg text-amber">{message && fieldText(message, locale)}</p>
      </div>
    );
  }

  const speaking = playback.playing;
  const orbState = recording ? 'listening' : busy ? 'working' : speaking ? 'speaking' : 'idle';
  const small = 'grid min-h-24 place-items-center gap-1 rounded-3xl bg-obsidian-2 p-2 text-lg font-medium';
  return (
    <div className="flex flex-1 flex-col">
      <div className="pt-5"><SyncStrip drafts={drafts} locale={locale} compact /></div>
      <div className="grid flex-1 place-content-center gap-3 py-6 text-center" role="status">
        <h1 className="text-4xl font-semibold">{fieldText(recording ? 'listening' : busy ? 'working' : 'speak', locale)}</h1>
        <p className={`min-h-14 text-xl ${message ? 'text-amber' : 'text-white/80'}`}>
          {fieldText(message ?? (recording ? 'stop' : 'tapToSpeak'), locale)}
        </p>
      </div>
      <div className="relative grid h-72 shrink-0 place-items-center">
        <span
          aria-hidden className="absolute left-1/2 top-0 size-[680px] -translate-x-1/2 rounded-full border-t border-coral/35"
          style={{ background: 'radial-gradient(circle at 50% 20%, rgb(242 78 91 / 0.2), rgb(26 28 32 / 0.6) 34%, transparent 58%)' }}
        />
        <VoiceOrb
          state={orbState}
          label={fieldText(recording ? 'stop' : 'tapToSpeak', locale)}
          analyser={recording ? recording.analyser : speaking && playback.channel === 'recording' ? getPlaybackAnalyser() : null}
          onPress={() => (recording ? recording.stop() : void speak())}
        />
      </div>
      <nav className="relative grid grid-cols-3 gap-3">
        <Link href="/field/capture" className={small}><CameraIcon className="text-4xl" />{fieldText('photo', locale)}</Link>
        <button type="button" disabled={recording !== null || busy} onClick={() => { setMessage(null); setMode('keypad'); }} className={`${small} disabled:opacity-40`}><KeypadIcon className="text-4xl" />{fieldText('keypad', locale)}</button>
        <Link href="/field/drafts" className={small}><PhoneIcon className="text-4xl" />{fieldText('entries', locale)}</Link>
      </nav>
    </div>
  );
}
