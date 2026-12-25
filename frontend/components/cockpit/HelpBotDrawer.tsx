'use client';

import { useRouter } from 'next/navigation';
import { useMutation } from '@tanstack/react-query';
import { ArrowRight, Send } from 'lucide-react';
import Link from 'next/link';
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { VoiceOrb } from '@/components/voice/VoiceOrb';
import { apiRequest } from '@/lib/api/client';
import { usePreferences } from '@/lib/api/hooks';
import type { HelpAnswer } from '@/lib/api/types';
import { playReadBack, stopPlayback } from '@/lib/audio/prompts';
import { startRecording, type RecordingHandle } from '@/lib/audio/recorder';
import { vadToRms } from '@/lib/voice/vad';
import { useErrorText, useT } from './context';
import { Button, Overlay, TextInput } from './ui_compat';

interface Exchange {
  id: number;
  question: string | null;
  answer: HelpAnswer | null;
  error: string | null;
}

/** Answers and links only. It sends no commands and changes no records. */
export default function HelpBotDrawer({ voice, onClose }: { voice: boolean; onClose: () => void }) {
  const { t, locale } = useT();
  const errorText = useErrorText();
  const { preferences } = usePreferences();
  const [text, setText] = useState('');
  const [exchanges, setExchanges] = useState<Exchange[]>([]);
  const [recording, setRecording] = useState<RecordingHandle | null>(null);
  const [micProblem, setMicProblem] = useState(false);
  const attempt = useRef<AbortController | null>(null);
  const counter = useRef(0);
  const router = useRouter();
  const { auto_speak: autoSpeak, voice_speed: rate, vad_threshold: vad } = preferences;

  const { mutate, isPending } = useMutation<HelpAnswer, Error, { question: string | null; audio: Blob | null }>({
    mutationFn: ({ question, audio }) => {
      if (!audio) return apiRequest<HelpAnswer & { route?: string | null }>('/assistant/ask', { method: 'POST', body: { question, locale } });
      const form = new FormData();
      form.set('audio', audio, audio.type.includes('mp4') ? 'question.mp4' : 'question.webm');
      form.set('locale', locale);
      return apiRequest<HelpAnswer>('/help/ask-voice', { method: 'POST', body: form, timeoutMs: 45_000 });
    },
    onSuccess: (answer, { question }) => {
      setExchanges((current) => [...current, { id: ++counter.current, question: question ?? answer.question, answer, error: null }]);
      const nav = (answer as { route?: string | null }).route;
      if (nav) router.push(nav);
      if (autoSpeak) void playReadBack({ text: answer.answer }, locale, { rate });
    },
    onError: (error, { question }) => {
      setExchanges((current) => [...current, { id: ++counter.current, question, answer: null, error: errorText(error) }]);
    },
  });

  const listen = useCallback(async () => {
    if (attempt.current) return;
    const w = window as unknown as {
      SpeechRecognition?: new () => {
        lang: string;
        interimResults: boolean;
        maxAlternatives: number;
        onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
        onerror: (() => void) | null;
        onend: (() => void) | null;
        start: () => void;
        stop: () => void;
      };
      webkitSpeechRecognition?: new () => {
        lang: string;
        interimResults: boolean;
        maxAlternatives: number;
        onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
        onerror: (() => void) | null;
        onend: (() => void) | null;
        start: () => void;
        stop: () => void;
      };
    };
    const SR = w.SpeechRecognition ?? w.webkitSpeechRecognition;
    if (SR) {
      setMicProblem(false);
      if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
        window.speechSynthesis.cancel();
      }
      const controller = new AbortController();
      attempt.current = controller;
      const rec = new SR() as unknown as {
        lang: string;
        continuous: boolean;
        interimResults: boolean;
        maxAlternatives: number;
        onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal?: boolean }> }) => void) | null;
        onerror: (() => void) | null;
        onend: (() => void) | null;
        start: () => void;
        stop: () => void;
      };
      rec.lang = locale === 'mr' ? 'mr-IN' : locale === 'hi' ? 'hi-IN' : 'en-IN';
      rec.continuous = true;
      rec.interimResults = true;
      rec.maxAlternatives = 1;

      let sent = false;
      let finalBuf = '';
      let lastInterim = '';
      let silenceTimer: ReturnType<typeof setTimeout> | null = null;

      const flushAndStop = () => {
        if (silenceTimer) { clearTimeout(silenceTimer); silenceTimer = null; }
        const text = (finalBuf || lastInterim).trim();
        if (!sent && text) {
          sent = true;
          mutate({ question: text, audio: null });
        }
        try { rec.stop(); } catch {}
      };

      rec.onresult = (event) => {
        let f = '';
        let inter = '';
        for (let i = 0; i < event.results.length; i++) {
          const r = event.results[i];
          const chunk = r?.[0]?.transcript ?? '';
          if (r?.isFinal) f += ' ' + chunk;
          else inter += ' ' + chunk;
        }
        finalBuf = f.trim();
        lastInterim = inter.trim();
        if (silenceTimer) clearTimeout(silenceTimer);
        silenceTimer = setTimeout(flushAndStop, 3000);
      };
      rec.onerror = () => {
        if (silenceTimer) { clearTimeout(silenceTimer); silenceTimer = null; }
        if (!sent && !finalBuf && !lastInterim) setMicProblem(true);
      };
      rec.onend = () => {
        if (silenceTimer) { clearTimeout(silenceTimer); silenceTimer = null; }
        const text = (finalBuf || lastInterim).trim();
        if (!sent && text) {
          sent = true;
          mutate({ question: text, audio: null });
        }
        attempt.current = null;
        setRecording(null);
      };
      controller.signal.addEventListener('abort', flushAndStop);
      try {
        rec.start();
        setRecording({ stop: flushAndStop, result: Promise.resolve(null) } as unknown as RecordingHandle);
      } catch {
        setMicProblem(true);
        attempt.current = null;
        setRecording(null);
      }
      return;
    }
    const controller = new AbortController();
    attempt.current = controller;
    setMicProblem(false);
    try {
      const handle = await startRecording({ signal: controller.signal, minSpeechRms: vadToRms(vad) });
      if (!handle) return;
      setRecording(handle);
      const result = await handle.result;
      if (result && result.speechDetected !== false) mutate({ question: null, audio: result.blob });
    } catch {
      setMicProblem(true);
    } finally {
      attempt.current = null;
      setRecording(null);
    }
  }, [locale, mutate, vad]);

  const start = useRef(voice ? listen : null);
  useEffect(() => {
    const begin = start.current;
    // One tick later, so React's development double-mount opens the mic once.
    const timer = window.setTimeout(() => void begin?.(), 0);
    return () => {
      window.clearTimeout(timer);
      attempt.current?.abort();
      stopPlayback();
    };
  }, []);

  const submit = (event: FormEvent): void => {
    event.preventDefault();
    const question = text.trim();
    if (!question || isPending) return;
    setText('');
    mutate({ question, audio: null });
  };

  return (
    <Overlay kind="drawer" title={t('Find and ask')} onClose={onClose}>
      <div className="flex min-h-full flex-col gap-4">
        <div className="flex-1 space-y-4" aria-live="polite">
          {exchanges.length === 0 && <p className="text-sm opacity-85">{t('Ask where something is or what a figure means. This helper only reads; it cannot change anything.')}</p>}
          {exchanges.map((item) => (
            <div key={item.id} className="space-y-2 text-sm">
              {item.question && <p className="ml-auto w-fit max-w-[85%] rounded-2xl bg-obsidian px-4 py-2.5 text-white">{item.question}</p>}
              {item.error && <p role="alert" className="max-w-[90%] rounded-2xl bg-amber/18 px-4 py-2.5">{item.error}</p>}
              {item.answer && (
                <div className="max-w-[90%] rounded-2xl bg-current/6 px-4 py-2.5">
                  <p className="whitespace-pre-line leading-relaxed">{item.answer.answer}</p>
                  {/* Only screens inside the cockpit; anything else is dropped. */}
                  {item.answer.links.filter((link) => /^\/cockpit(?:[/?#]|$)/.test(link.href)).map((link) => (
                    <Link key={link.href} href={link.href} onClick={onClose} className="mt-2 flex items-center gap-2 font-medium underline underline-offset-4">{link.label}<ArrowRight size={14} /></Link>
                  ))}
                </div>
              )}
            </div>
          ))}
          {isPending && <p role="status" className="animate-pulse text-sm">{t('Looking…')}</p>}
        </div>
        {micProblem && <p role="alert" className="text-sm">{t('The microphone could not be opened. You can type instead.')}</p>}
        <div className="grid h-40 place-items-center overflow-hidden">
          <VoiceOrb size={96} state={recording ? 'listening' : isPending ? 'working' : 'idle'} analyser={recording?.analyser ?? null} label={recording ? t('Stop') : t('Ask by voice')} onPress={() => (recording ? recording.stop() : void listen())} />
        </div>
        <form onSubmit={submit} className="flex gap-2">
          <TextInput value={text} onChange={(event) => setText(event.target.value)} aria-label={t('Your question')} placeholder={t('e.g. What is my current cement stock?')} maxLength={500} />
          <Button look="primary" type="submit" disabled={!text.trim()} pending={isPending} aria-label={t('Ask')}><Send size={16} /></Button>
        </form>
      </div>
    </Overlay>
  );
}
