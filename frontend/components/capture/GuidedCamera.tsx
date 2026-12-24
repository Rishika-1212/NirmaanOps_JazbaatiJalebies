'use client';

import { useCallback, useEffect, useRef, useState, type ChangeEvent } from 'react';
import { CameraIcon, CheckIcon, RepeatIcon } from '@/components/voice/icons';
import type { Locale } from '@/lib/api/types';
import { playPrompt, promptText, stopPlayback } from '@/lib/audio/prompts';
import { chooseHint, measureFrame, SAMPLE_HEIGHT, SAMPLE_WIDTH, type CaptureHint } from '@/lib/capture/quality';
import { fieldText } from '@/lib/field/strings';

const CHECK_INTERVAL_MS = 400;
/** A hint must hold for this many checks, so passing blur says nothing. */
const STABLE_CHECKS = 3;
const SPEAK_GAP_MS = 6_000;
const LONGEST_SIDE = 2_000;
const JPEG_QUALITY = 0.85;

export interface GuidedCameraProps {
  locale: Locale;
  voiceSpeed: number;
  speakHints: boolean;
  busy: boolean;
  /** The photo as JPEG. Hashing and the direct upload happen in lib/offline. */
  onPhoto: (photo: { blob: Blob; capturedAt: number }) => void;
}

interface Shot {
  blob: Blob;
  url: string;
  capturedAt: number;
}

async function drawToJpeg(source: CanvasImageSource, width: number, height: number): Promise<Blob> {
  const scale = Math.min(1, LONGEST_SIDE / Math.max(width, height));
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  const context = canvas.getContext('2d');
  if (!context) throw new Error('Canvas is not available.');
  context.drawImage(source, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error('Empty photo.'))), 'image/jpeg', JPEG_QUALITY);
  });
}

export function GuidedCamera({ locale, voiceSpeed, speakHints, busy, onPhoto }: GuidedCameraProps) {
  const video = useRef<HTMLVideoElement>(null);
  const [camera, setCamera] = useState<'opening' | 'live' | 'unavailable'>('opening');
  const [hint, setHint] = useState<CaptureHint | null>(null);
  const [shot, setShot] = useState<Shot | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (shot) return;
    let stream: MediaStream | null = null;
    let disposed = false;
    const open = async (): Promise<void> => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: false,
          video: { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1440 } },
        });
        const element = video.current;
        if (disposed || !element) {
          stream.getTracks().forEach((track) => track.stop());
          return;
        }
        element.srcObject = stream;
        await element.play();
        if (!disposed) setCamera('live');
      } catch {
        if (!disposed) setCamera('unavailable');
      }
    };
    void open();
    return () => {
      disposed = true;
      stream?.getTracks().forEach((track) => track.stop());
    };
  }, [shot]);

  useEffect(() => {
    if (camera !== 'live' || shot) return;
    const canvas = document.createElement('canvas');
    canvas.width = SAMPLE_WIDTH;
    canvas.height = SAMPLE_HEIGHT;
    const context = canvas.getContext('2d', { willReadFrequently: true });
    if (!context) return;
    let candidate: CaptureHint | null = null;
    let streak = 0;
    let speaking = false;
    let spokenAt = 0;

    const timer = window.setInterval(() => {
      const element = video.current;
      if (!element || element.readyState < 2) return;
      context.drawImage(element, 0, 0, SAMPLE_WIDTH, SAMPLE_HEIGHT);
      const { data } = context.getImageData(0, 0, SAMPLE_WIDTH, SAMPLE_HEIGHT);
      const found = chooseHint(measureFrame(data, SAMPLE_WIDTH, SAMPLE_HEIGHT));
      streak = found === candidate ? streak + 1 : 1;
      candidate = found;
      if (streak < STABLE_CHECKS) return;
      setHint(found);
      if (!found || !speakHints || speaking || Date.now() - spokenAt < SPEAK_GAP_MS) return;
      speaking = true;
      void playPrompt(found, locale, { rate: voiceSpeed }).then(() => {
        speaking = false;
        spokenAt = Date.now();
      });
    }, CHECK_INTERVAL_MS);
    return () => {
      window.clearInterval(timer);
      stopPlayback();
    };
  }, [camera, shot, locale, voiceSpeed, speakHints]);

  useEffect(() => {
    if (!shot) return;
    return () => URL.revokeObjectURL(shot.url);
  }, [shot]);

  const keep = useCallback((blob: Blob) => {
    setFailed(false);
    setShot({ blob, url: URL.createObjectURL(blob), capturedAt: Date.now() });
  }, []);

  const takePhoto = async (): Promise<void> => {
    const element = video.current;
    if (!element || element.videoWidth === 0) return;
    try {
      keep(await drawToJpeg(element, element.videoWidth, element.videoHeight));
    } catch {
      setFailed(true);
    }
  };

  const chooseFile = async (event: ChangeEvent<HTMLInputElement>): Promise<void> => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    try {
      const bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' });
      keep(await drawToJpeg(bitmap, bitmap.width, bitmap.height));
      bitmap.close();
    } catch {
      setFailed(true);
    }
  };

  const retake = (): void => {
    setShot(null);
    setHint(null);
    setCamera('opening');
  };

  return (
    <section className="flex w-full flex-1 flex-col gap-4 text-white">
      <div className="relative min-h-[320px] flex-1 overflow-hidden rounded-[28px] bg-black">
        {shot ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={shot.url} alt="" className="absolute inset-0 size-full object-contain" />
        ) : (
          <video ref={video} muted playsInline className="absolute inset-0 size-full object-cover" />
        )}
        {!shot && camera === 'live' && (
          <>
            <span aria-hidden className={`pointer-events-none absolute inset-5 rounded-2xl border-4 ${hint ? 'border-amber/80' : 'border-emerald/90'}`} />
            <p role="status" className={`absolute inset-x-5 bottom-8 mx-auto w-fit rounded-full px-5 py-2.5 text-xl font-semibold text-obsidian ${hint ? 'bg-amber' : 'bg-emerald'}`}>
              {hint ? promptText(hint, locale) : fieldText('photoGood', locale)}
            </p>
          </>
        )}
        {!shot && camera === 'opening' && <p className="absolute inset-0 grid place-items-center text-xl">{fieldText('loading', locale)}</p>}
        {!shot && camera === 'unavailable' && (
          <div className="absolute inset-0 grid place-content-center gap-5 p-6 text-center">
            <p className="text-xl">{fieldText('cameraOff', locale)}</p>
            <label className="grid min-h-20 cursor-pointer place-items-center rounded-3xl bg-coral px-6 text-xl font-semibold focus-within:outline-2">
              {fieldText('openCamera', locale)}
              <input type="file" accept="image/*" capture="environment" onChange={(event) => void chooseFile(event)} className="sr-only" />
            </label>
          </div>
        )}
      </div>
      {failed && <p role="alert" className="text-center text-lg text-amber">{fieldText('notSaved', locale)}</p>}
      {shot ? (
        <div className="grid grid-cols-2 gap-3">
          <button type="button" disabled={busy} onClick={() => onPhoto({ blob: shot.blob, capturedAt: shot.capturedAt })} className="grid min-h-24 place-items-center rounded-3xl bg-emerald text-xl font-semibold text-obsidian disabled:opacity-40">
            <CheckIcon className="text-4xl" />{fieldText('usePhoto', locale)}
          </button>
          <button type="button" disabled={busy} onClick={retake} className="grid min-h-24 place-items-center rounded-3xl bg-white/14 text-xl font-semibold disabled:opacity-40">
            <RepeatIcon className="text-4xl" />{fieldText('retake', locale)}
          </button>
        </div>
      ) : (
        <button type="button" disabled={camera !== 'live'} onClick={() => void takePhoto()} aria-label={fieldText('takePhoto', locale)} className="mx-auto grid size-24 place-items-center rounded-full border-4 border-white bg-coral text-5xl disabled:opacity-40">
          <CameraIcon />
        </button>
      )}
    </section>
  );
}
