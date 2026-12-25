'use client';

import type { UseQueryResult } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { CapacityPanel } from '@/components/cockpit/charts/panels';
import { useCockpit, useErrorText, useT } from '@/components/cockpit/context';
import { INTERLOCK } from '@/components/cockpit/labels';
import { Pill } from '@/components/cockpit/Pill';
import { Button, DataTable, Figure, Loaded, NotAvailable, PageTitle, Panel, Segmented } from '@/components/cockpit/ui_compat';
import { ApiError, safeHref } from '@/lib/api/client';
import { useApi } from '@/lib/api/hooks';
import type { VoiceFeed, VoiceLogRow } from '@/lib/api/types';
import { formatDateTime, formatNumber } from '@/lib/format';
import { newId } from '@/lib/offline/db';
import {
  type AudioRecorderHandle,
  type RecordedAudio,
  type VoiceTurn,
  MAX_VOICE_SECONDS,
  answerVoiceAction,
  sendVoiceTurn,
  speak,
  startAudioRecording,
  stopSpeaking,
} from '@/lib/voice-preview';

const WINDOWS = ['all', 'daily', 'weekly', 'monthly'] as const;
const LABEL = { all: 'All', daily: 'Daily', weekly: 'Weekly', monthly: 'Monthly' } as const;

const ACTION: Record<string, string> = { 'receipt.create': 'Material received', 'stock.issue': 'Material used' };

type VoiceState =
  | 'idle' | 'requesting_permission' | 'recording' | 'processing' | 'answered'
  | 'confirmed' | 'rejected' | 'closed' | 'error';

/** The server's own words for what it refused; anything else gets the shared wording. */
function useVoiceError(): (error: unknown) => string {
  const { t } = useT();
  const shared = useErrorText();
  return (error) => {
    if (error instanceof DOMException) return t('The microphone is blocked or not available.');
    if (error instanceof ApiError && /^(VOICE|ACTION)_/.test(error.code)) return t(error.message);
    return shared(error);
  };
}

export default function VoiceFeedPage() {
  const { t, locale } = useT();
  const { open } = useCockpit();
  const errorText = useVoiceError();
  const [range, setRange] = useState<(typeof WINDOWS)[number]>('all');
  const query = useApi<VoiceFeed>('voice', `/voice/feed?window=${range}`);

  const [voiceState, setVoiceState] = useState<VoiceState>('idle');
  const [elapsedSec, setElapsedSec] = useState(0);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [turn, setTurn] = useState<VoiceTurn | null>(null);
  const [answering, setAnswering] = useState<'confirm' | 'cancel' | null>(null);
  const recorderRef = useRef<AudioRecorderHandle | null>(null);
  /** Kept until it is answered, so a retry sends the same recording under the same key. */
  const [unsent, setUnsent] = useState<{ audio: RecordedAudio; key: string } | null>(null);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      recorderRef.current?.cancel();
      stopSpeaking();
    };
  }, []);

  useEffect(() => {
    if (voiceState !== 'recording') return;
    const id = setInterval(() => setElapsedSec((s) => s + 1), 1000);
    return () => clearInterval(id);
  }, [voiceState]);

  async function handleStartRecording() {
    stopSpeaking();
    setErrorMsg(null);
    setTurn(null);
    setUnsent(null);
    setElapsedSec(0);
    setVoiceState('requesting_permission');
    try {
      const handle = await startAudioRecording();
      if (!mounted.current) {
        handle.cancel();
        return;
      }
      recorderRef.current = handle;
      setVoiceState('recording');
    } catch (error) {
      setVoiceState('error');
      setErrorMsg(errorText(error));
    }
  }

  async function send(recording: { audio: RecordedAudio; key: string }) {
    setErrorMsg(null);
    setVoiceState('processing');
    try {
      const result = await sendVoiceTurn(recording.audio, recording.key);
      if (!mounted.current) return;
      setUnsent(null);
      setTurn(result);
      setVoiceState('answered');
      speak(result.reply, locale);
      void query.refetch();
    } catch (error) {
      // A refused recording (4xx) stays refused; only a failed attempt is worth repeating.
      const retry = !(error instanceof ApiError) || error.retryable;
      setUnsent(retry ? recording : null);
      setVoiceState('error');
      setErrorMsg(errorText(error));
    }
  }

  async function handleStopAndUpload() {
    const handle = recorderRef.current;
    if (!handle) return;
    recorderRef.current = null;
    setVoiceState('processing');
    try {
      const audio = await handle.stop();
      if (audio.blob.size === 0) {
        setVoiceState('error');
        setErrorMsg(t('Nothing was recorded. Please try again.'));
        return;
      }
      await send({ audio, key: newId() });
    } catch (error) {
      setVoiceState('error');
      setErrorMsg(errorText(error));
    }
  }

  const stopRef = useRef(handleStopAndUpload);
  useEffect(() => {
    stopRef.current = handleStopAndUpload;
  });
  useEffect(() => {
    if (voiceState === 'recording' && elapsedSec >= MAX_VOICE_SECONDS) void stopRef.current();
  }, [voiceState, elapsedSec]);

  function handleCancelRecording() {
    recorderRef.current?.cancel();
    recorderRef.current = null;
    setVoiceState('idle');
  }

  async function answer(kind: 'confirm' | 'cancel') {
    if (!turn?.action || answering) return;
    setAnswering(kind);
    setErrorMsg(null);
    stopSpeaking();
    try {
      await answerVoiceAction(turn.action.id, kind);
      setVoiceState(kind === 'confirm' ? 'confirmed' : 'rejected');
      void query.refetch();
    } catch (error) {
      setErrorMsg(errorText(error));
      // Expired, changed or already handled: there is nothing left to answer.
      if (error instanceof ApiError && error.code.startsWith('ACTION_')) setVoiceState('closed');
    } finally {
      setAnswering(null);
    }
  }

  const busy = voiceState === 'requesting_permission' || voiceState === 'processing' || answering !== null;

  return (
    <>
      <PageTitle
        title={t('Voice Feed')}
        actions={
          <div className="flex flex-wrap gap-2">
            {voiceState === 'recording' ? (
              <>
                <Button look="dark" onClick={handleStopAndUpload}>
                  {t('Stop & Transcribe')} ({elapsedSec}s)
                </Button>
                <Button onClick={handleCancelRecording}>{t('Cancel')}</Button>
              </>
            ) : (
              <Button look="dark" disabled={busy} onClick={handleStartRecording}>
                {voiceState === 'requesting_permission'
                  ? t('Requesting mic...')
                  : voiceState === 'processing'
                    ? t('Transcribing...')
                    : t('Record voice')}
              </Button>
            )}
            <Button onClick={() => open({ kind: 'help', voice: true })}>{t('Help')}</Button>
          </div>
        }
      >
        {t('What was said on site, and what it became.')}
      </PageTitle>

      {voiceState !== 'idle' && (
        <Panel title={t('Voice capture')} className="mb-2.5">
          <div className="space-y-2 text-sm" aria-live="polite">
            {voiceState === 'recording' && <p>{t('Listening. Say one entry, then stop.')}</p>}
            {voiceState === 'processing' && <p>{t('Transcribing...')}</p>}
            {turn && (
              <>
                {turn.simulated && <p className="text-sm font-semibold text-amber">{t('Simulated (replay mode)')}</p>}
                <p><strong>{t('Transcript')}:</strong> “{turn.transcript}”</p>
                {turn.action && <p><strong>{t('Extracted action')}:</strong> {t(ACTION[turn.action.command] ?? turn.action.command)}</p>}
                <p className="text-base font-medium">{turn.reply}</p>
              </>
            )}
            {errorMsg && <p role="alert" className="text-red-300">{errorMsg}</p>}
            {voiceState === 'error' && unsent && <Button disabled={busy} onClick={() => void send(unsent)}>{t('Send again')}</Button>}
            {voiceState === 'answered' && turn?.action && (
              <div className="flex gap-2 pt-1">
                <Button look="primary" disabled={busy} onClick={() => void answer('confirm')}>
                  {answering === 'confirm' ? t('Confirming...') : t('Confirm')}
                </Button>
                <Button disabled={busy} onClick={() => void answer('cancel')}>{t('Reject')}</Button>
              </div>
            )}
            {voiceState === 'answered' && turn && !turn.action && <p className="opacity-80">{t('Nothing to save yet. Record again.')}</p>}
            {voiceState === 'confirmed' && <p className="text-emerald">{t('Confirmed and saved.')}</p>}
            {voiceState === 'rejected' && <p className="opacity-80">{t('Rejected without saving.')}</p>}
          </div>
        </Panel>
      )}
      <div className="grid gap-2.5 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <div className="grid gap-2.5 sm:grid-cols-2">
          <Tile query={query} title={t('Logs today')} pick={(data) => data.logs_today} />
          <Tile query={query} title={t('Sites reporting')} pick={(data) => data.sites_reporting} />
          <Tile query={query} title={t('Matched automatically')} pick={(data) => data.auto_matched} />
          <Tile query={query} title={t('Pending action')} pick={(data) => data.pending_action} />
        </div>
        <CapacityPanel query={query} pick={(data) => data.match_by_site} title={t('Voice match by site')} height={310} />
      </div>
      <Panel title={t('Live voice log')} height={460} className="mt-2.5" action={<Segmented label={t('Period')} value={range} onChange={setRange} options={WINDOWS.map((value) => ({ value, label: t(LABEL[value]) }))} />}>
        <Loaded query={query}>
          {(data) => <DataTable<VoiceLogRow> caption={t('Live voice log')} rows={data.rows} rowKey={(row) => row.id} empty={t('Nothing has been said in this period.')} columns={[
            { key: 'who', header: t('Worker / site'), render: (row) => <span>{row.speaker_name}<span className="block text-xs opacity-80">{row.site_name}</span></span> },
            { key: 'at', header: t('When'), render: (row) => <span className="num text-[13px]">{formatDateTime(row.at, locale)}</span> },
            { key: 'audio', header: t('Audio / transcript'), render: (row) => <Spoken row={row} /> },
            { key: 'action', header: t('Extracted action'), render: (row) => <span className="block max-w-64 whitespace-normal">{row.extracted_action ?? <NotAvailable />}</span> },
            { key: 'confidence', header: t('Confidence'), numeric: true, render: (row) => row.confidence_percent === null ? <NotAvailable /> : <span className="num">{formatNumber(row.confidence_percent)}%</span> },
            { key: 'state', header: t('Interlock state'), render: (row) => <Pill of={INTERLOCK[row.interlock_state]} /> },
          ]} />}
        </Loaded>
      </Panel>
    </>
  );
}

function Spoken({ row }: { row: VoiceLogRow }) {
  const audio = safeHref(row.audio_url);
  return (
    <div className="max-w-80 whitespace-normal">
      {audio && <audio controls preload="none" src={audio} className="mb-1 h-8 w-56" />}
      {row.transcript ? <p>“{row.transcript}”</p> : <NotAvailable />}
      {row.transcript_translation && <p className="text-xs opacity-80">{row.transcript_translation}</p>}
    </div>
  );
}

function Tile({ query, title, pick }: { query: UseQueryResult<VoiceFeed, Error>; title: string; pick: (data: VoiceFeed) => VoiceFeed['logs_today'] }) {
  return <Panel title={title} tone="kpi" height={150}><Loaded query={query}>{(data) => <Figure metric={pick(data)} size="text-4xl" />}</Loaded></Panel>;
}
