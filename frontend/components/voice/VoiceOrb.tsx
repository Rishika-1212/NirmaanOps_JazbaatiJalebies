'use client';

import { useEffect, useRef } from 'react';
import { createSampleBuffer, readRms } from '@/lib/audio/recorder';
import { MicIcon, SpeakerIcon, StopIcon } from './icons';

export type OrbState = 'idle' | 'listening' | 'working' | 'speaking' | 'disabled';

export interface VoiceOrbProps {
  state: OrbState;
  label: string;
  onPress: () => void;
  /** From the recorder while listening, or the prompt player while speaking. */
  analyser?: AnalyserNode | null;
  /** Diameter of the button; never drawn below 96 px. */
  size?: number;
}

const RING_COUNT = 3;
const ATTACK = 0.45;
const RELEASE = 0.12;

/**
 * The microphone button. Rings follow the live level by writing `transform` and
 * `opacity` straight to the elements each frame, without rendering React.
 */
export function VoiceOrb({ state, label, onPress, analyser = null, size = 136 }: VoiceOrbProps) {
  const rings = useRef<Array<HTMLSpanElement | null>>([]);
  const core = useRef<HTMLSpanElement | null>(null);
  const diameter = Math.max(96, size);
  const animated = (state === 'listening' || state === 'speaking') && analyser !== null;

  useEffect(() => {
    if (!animated || !analyser) return;
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const samples = createSampleBuffer(analyser);
    const ringElements = [...rings.current];
    const coreElement = core.current;
    const history = new Array<number>(RING_COUNT * 6).fill(0);
    let level = 0;
    let frame = 0;

    const draw = (): void => {
      // Speech sits around 0.02-0.2 RMS; the root spreads that over the range.
      const target = Math.min(1, Math.sqrt(readRms(analyser, samples)) * 2.1);
      level += (target - level) * (target > level ? ATTACK : RELEASE);
      history.pop();
      history.unshift(level);
      ringElements.forEach((ring, index) => {
        if (!ring) return;
        const delayed = history[index * 6] ?? 0;
        const scale = still ? 1.15 + index * 0.2 : 1.06 + index * 0.13 + delayed * (0.28 + index * 0.2);
        ring.style.transform = `scale(${scale.toFixed(3)})`;
        ring.style.opacity = String(Math.min(0.75, 0.16 + delayed * (0.7 - index * 0.16)).toFixed(3));
      });
      if (coreElement && !still) coreElement.style.transform = `scale(${(1 + level * 0.06).toFixed(3)})`;
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(frame);
      ringElements.forEach((ring) => {
        if (!ring) return;
        ring.style.transform = '';
        ring.style.opacity = '';
      });
      if (coreElement) coreElement.style.transform = '';
    };
  }, [analyser, animated]);

  const busy = state === 'working';
  const inactive = state === 'disabled' || busy;
  const Glyph = state === 'listening' ? StopIcon : state === 'speaking' ? SpeakerIcon : MicIcon;

  return (
    <button
      type="button"
      onClick={onPress}
      disabled={inactive}
      aria-label={label}
      aria-pressed={state === 'listening'}
      aria-busy={busy}
      className="relative grid touch-manipulation select-none place-items-center rounded-full text-white disabled:opacity-60"
      style={{ width: diameter, height: diameter }}
    >
      {Array.from({ length: RING_COUNT }, (_, index) => (
        <span
          key={index}
          ref={(element) => {
            rings.current[index] = element;
          }}
          aria-hidden
          className={`pointer-events-none absolute inset-0 rounded-full border-2 border-coral bg-coral/10 will-change-transform ${
            animated ? 'opacity-20' : state === 'idle' && index === 0 ? 'animate-breathe' : 'opacity-0'
          }`}
        />
      ))}
      <span
        ref={core}
        aria-hidden
        className="absolute inset-0 rounded-full will-change-transform"
        style={{
          background: 'radial-gradient(circle at 34% 26%, #ff97a0 0%, #f24e5b 46%, #c42f3f 100%)',
          boxShadow: '0 18px 60px rgb(242 78 91 / 0.45), inset 0 2px 10px rgb(255 255 255 / 0.35)',
        }}
      />
      {busy && (
        <span aria-hidden className="absolute -inset-2 animate-spin-slow rounded-full border-4 border-white/15 border-t-coral" />
      )}
      <Glyph className="relative" style={{ width: diameter * 0.36, height: diameter * 0.36 }} />
    </button>
  );
}
