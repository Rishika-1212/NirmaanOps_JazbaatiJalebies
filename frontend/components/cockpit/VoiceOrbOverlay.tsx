'use client';

import { useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { useMutation } from '@tanstack/react-query';
import { Mic, Pause, RotateCcw, Trash2, X, Sparkles } from 'lucide-react';
import { apiRequest } from '@/lib/api/client';
import { usePreferences } from '@/lib/api/hooks';
import { playReadBack, stopPlayback } from '@/lib/audio/prompts';

type AssistantAnswer = {
  question: string;
  answer: string;
  route?: string | null;
  highlight_key?: string | null;
};

type SpeechResultEvent = {
  results: ArrayLike<ArrayLike<{ transcript: string }>>;
};

type SpeechRec = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((ev: SpeechResultEvent) => void) | null;
  onerror: ((ev: Event) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
};

type SpeechRecCtor = new () => SpeechRec;

export function VoiceOrbOverlay() {
  const router = useRouter();
  const { preferences: prefs } = usePreferences();
  const rawLang = typeof document !== 'undefined' ? (document.documentElement.lang || 'en').slice(0, 2).toLowerCase() : 'en';
  const locale = (rawLang === 'hi' ? 'hi' : rawLang === 'mr' ? 'mr' : 'en') as 'en' | 'hi' | 'mr';
  const rate = prefs?.voice_speed ?? 1;

  const [open, setOpen] = useState(false);
  const [listening, setListening] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [transcript, setTranscript] = useState('');
  const [reply, setReply] = useState<AssistantAnswer | null>(null);
  const [error, setError] = useState<string | null>(null);

  const recRef = useRef<SpeechRec | null>(null);
  const silenceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const finalTextRef = useRef('');

  const ask = useMutation({
    mutationFn: (question: string) =>
      apiRequest<AssistantAnswer>('/assistant/ask', {
        method: 'POST',
        body: { question, locale },
      }),
    onSuccess: (data) => {
      setReply(data);
      if (data.route) router.push(data.route);
      if (prefs?.auto_speak !== false) {
        void playReadBack({ text: data.answer }, locale, { rate });
      }
    },
    onError: () => setError('Could not reach NirmaanOps AI. Please try again.'),
  });

  useEffect(() => {
    if (!listening) return;
    const t = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [listening]);

  const stopMic = (submit: boolean) => {
    if (silenceRef.current) clearTimeout(silenceRef.current);
    try {
      recRef.current?.stop();
    } catch {}
    setListening(false);
    const q = finalTextRef.current.trim();
    if (submit && q) {
      ask.mutate(q);
    }
  };

  const startMic = () => {
    setError(null);
    setReply(null);
    stopPlayback();
    const W = window as Window & { SpeechRecognition?: SpeechRecCtor; webkitSpeechRecognition?: SpeechRecCtor };
    const Ctor = W.SpeechRecognition ?? W.webkitSpeechRecognition;
    if (!Ctor) {
      setError('Speech recognition is not supported in this browser. Try Chrome or Edge.');
      return;
    }
    const rec: SpeechRec = new Ctor();
    rec.lang = locale === 'hi' ? 'hi-IN' : locale === 'mr' ? 'mr-IN' : 'en-IN';
    rec.continuous = true;
    rec.interimResults = true;
    finalTextRef.current = '';
    setTranscript('');
    setSeconds(0);

    rec.onresult = (ev: SpeechResultEvent) => {
      let full = '';
      for (let i = 0; i < ev.results.length; i++) {
        const text = ev.results[i]?.[0]?.transcript;
        if (text) full += text + ' ';
      }
      finalTextRef.current = full.trim();
      setTranscript(full.trim());
      if (silenceRef.current) clearTimeout(silenceRef.current);
      silenceRef.current = setTimeout(() => stopMic(true), 2500);
    };
    rec.onerror = () => {
      setListening(false);
      setError('Mic could not hear clearly. Tap the orb to retry.');
    };
    rec.onend = () => setListening(false);

    recRef.current = rec;
    setListening(true);
    rec.start();
  };

  const resetAll = () => {
    stopMic(false);
    stopPlayback();
    finalTextRef.current = '';
    setTranscript('');
    setReply(null);
    setError(null);
    setSeconds(0);
  };

  const fmt = (s: number) =>
    `${String(Math.floor(s / 60)).padStart(2, '0')} : ${String(s % 60).padStart(2, '0')}`;

  return (
    <>
      {/* Floating translucent mic trigger */}
      <button
        type="button"
        onClick={() => {
          setOpen(true);
          if (!listening) startMic();
        }}
        aria-label="Voice Assistant"
        className="fixed bottom-5 left-1/2 z-40 flex h-14 w-14 -translate-x-1/2 items-center justify-center opacity-95 hover:opacity-100 animate-pulse rounded-full bg-gradient-to-br from-[#E85D4A]/95 via-[#D94E3B]/95 to-[#C2410C]/95 text-white shadow-[0_12px_36px_rgba(232,93,74,0.42)] ring-4 ring-white/40 backdrop-blur-md transition hover:scale-105 active:scale-95"
      >
        <Mic size={26} />
      </button>

      {/* Full-screen Voice Orb Overlay */}
      {open && (
        <div className="fixed inset-0 z-50 flex flex-col items-center justify-between bg-gradient-to-b from-[#FAF7F2]/95 via-[#F5EFE6]/95 to-[#EFE7DB]/95 px-6 py-8 backdrop-blur-xl">
          {/* Top bar */}
          <div className="flex w-full max-w-md items-center justify-between">
            <span className="text-sm font-semibold tracking-wide text-stone-800/80">
              NirmaanOps Voice
            </span>
            <button
              type="button"
              onClick={() => {
                resetAll();
                setOpen(false);
              }}
              aria-label="Close voice assistant"
              className="flex h-10 w-10 items-center justify-center rounded-full bg-white/80 text-stone-900 shadow-sm hover:bg-white"
            >
              <X size={18} />
            </button>
          </div>

          {/* Center headline + glowing orb + waveform */}
          <div className="flex w-full max-w-md flex-col items-center gap-6 text-center">
            <h2 className="text-2xl font-medium text-stone-900">
              {listening
                ? 'Listening...'
                : ask.isPending
                  ? 'Analyzing live site data...'
                  : reply
                    ? 'Here is what I found'
                    : 'Tap the mic and ask anything'}
            </h2>

            {/* Animated Glowing Orb */}
            <button
              type="button"
              onClick={() => (listening ? stopMic(true) : startMic())}
              className="relative flex h-44 w-44 items-center justify-center rounded-full focus:outline-none"
            >
              <span
                className={`absolute inset-0 rounded-full bg-[#E85D4A]/30 blur-xl transition-transform ${
                  listening ? 'scale-125 animate-pulse' : 'scale-100'
                }`}
              />
              <span
                className={`absolute inset-3 rounded-full bg-gradient-to-tr from-[#C2410C] via-[#E85D4A] to-[#F97316] shadow-[0_0_50px_rgba(232,93,74,0.50)] ${
                  listening ? 'animate-pulse' : ''
                }`}
              />
              <span className="relative z-10 text-2xl font-semibold tracking-widest text-white">
                {fmt(seconds)}
              </span>
            </button>

            {/* Simple waveform bars */}
            <div className="flex h-10 items-center justify-center gap-1.5">
              {[18, 30, 22, 38, 16, 34, 24, 36, 20, 28, 14].map((h, i) => (
                <span
                  key={i}
                  style={{ height: listening ? `${h}px` : '6px' }}
                  className={`w-1 rounded-full bg-[#D94E3B]/80 transition-all duration-300 ${
                    listening ? 'animate-pulse' : ''
                  }`}
                />
              ))}
            </div>

            {/* Live transcript or AI answer card */}
            {transcript && (
              <p className="max-w-sm text-base font-medium text-stone-900">
                “{transcript}”
              </p>
            )}

            {reply && (
              <div className="w-full rounded-2xl bg-white/85 p-4 text-left shadow-sm ring-1 ring-stone-300/70">
                <div className="mb-1 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-[#C2410C]">
                  <Sparkles size={14} /> NirmaanOps AI
                </div>
                <p className="text-sm leading-relaxed text-stone-900">{reply.answer}</p>
              </div>
            )}

            {error && <p className="text-sm text-rose-600">{error}</p>}
          </div>

          {/* Bottom circular controls */}
          <div className="flex w-full max-w-xs items-center justify-between">
            <button
              type="button"
              onClick={() => {
                resetAll();
                startMic();
              }}
              aria-label="Retry"
              className="flex h-12 w-12 items-center justify-center rounded-full bg-white text-stone-900 shadow-sm hover:bg-stone-100"
            >
              <RotateCcw size={18} />
            </button>

            <button
              type="button"
              onClick={() => (listening ? stopMic(true) : startMic())}
              aria-label={listening ? 'Pause and ask' : 'Start listening'}
              className="flex h-20 w-20 items-center justify-center rounded-full bg-gradient-to-br from-[#E85D4A] to-[#C2410C] text-white shadow-[0_10px_28px_rgba(232,93,74,0.42)] ring-8 ring-[#E85D4A]/30"
            >
              {listening ? <Pause size={28} /> : <Mic size={28} />}
            </button>

            <button
              type="button"
              onClick={resetAll}
              aria-label="Clear"
              className="flex h-12 w-12 items-center justify-center rounded-full bg-white text-stone-900 shadow-sm hover:bg-rose-50 hover:text-rose-600"
            >
              <Trash2 size={18} />
            </button>
          </div>
        </div>
      )}
    </>
  );
}
