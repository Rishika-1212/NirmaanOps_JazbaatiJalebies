export const MAX_RECORDING_MS = 30_000;

export const MAX_RECORDING_BYTES = 2_000_000;
export const SILENCE_STOP_MS = 1_500;
export const NO_SPEECH_STOP_MS = 8_000;

const TIMESLICE_MS = 250;
const METER_INTERVAL_MS = 50;
const AUDIO_BITS_PER_SECOND = 32_000;
const FFT_SIZE = 1024;





export type RecorderErrorCode =
  | 'unsupported'
  | 'permission_denied'
  | 'no_microphone'
  | 'microphone_busy'
  | 'already_recording'
  | 'empty_recording'
  | 'too_large'
  | 'failed';

export class RecorderError extends Error {
  readonly code: RecorderErrorCode;

  constructor(code: RecorderErrorCode, message: string) {
    super(message);
    this.name = 'RecorderError';
    this.code = code;
  }
}

export type StopReason =
  | 'manual'
  | 'silence'
  | 'no_speech'
  | 'max_duration'
  | 'max_bytes'
  | 'interrupted';

export interface RecordingResult {
  blob: Blob;
  mimeType: string;
  durationMs: number;
  
  capturedAt: number;
  stopReason: StopReason;
  
  speechDetected: boolean | null;
}

export interface RecordingHandle {
  
  readonly analyser: AnalyserNode | null;
  readonly mimeType: string;
  readonly capturedAt: number;
  
  stop(): void;
  
  cancel(): void;
  readonly result: Promise<RecordingResult | null>;
}

export interface RecorderOptions {
  maxDurationMs?: number;
  maxBytes?: number;
  silenceMs?: number;
  noSpeechMs?: number;
  
  autoStop?: boolean;
  
  minSpeechRms?: number;
  
  signal?: AbortSignal;
}





type WebkitWindow = Window & { webkitAudioContext?: typeof AudioContext };
type AudioSessionType = 'auto' | 'playback' | 'play-and-record';
type AudioSessionNavigator = Navigator & { audioSession?: { type: string } };

let sharedContext: AudioContext | null = null;


export function getAudioContext(): AudioContext | null {
  if (typeof window === 'undefined') return null;
  if (sharedContext && sharedContext.state !== 'closed') return sharedContext;
  const Ctor = window.AudioContext ?? (window as WebkitWindow).webkitAudioContext;
  if (!Ctor) return null;
  try {
    sharedContext = new Ctor({ latencyHint: 'interactive' });
  } catch {
    sharedContext = null;
  }
  return sharedContext;
}


export function unlockAudio(): AudioContext | null {
  const context = getAudioContext();
  if (!context) return null;
  if (context.state !== 'running') {
    void context.resume().catch(() => undefined);
    try {
      const source = context.createBufferSource();
      source.buffer = context.createBuffer(1, 1, context.sampleRate);
      source.connect(context.destination);
      source.start(0);
    } catch {
    }
  }
  return context;
}


export function setAudioSession(type: AudioSessionType): void {
  if (typeof navigator === 'undefined') return;
  const session = (navigator as AudioSessionNavigator).audioSession;
  if (!session) return;
  try {
    session.type = type;
  } catch {
  }
}





const playbackStoppers = new Set<() => void>();


export function onBeforeRecording(stop: () => void): () => void {
  playbackStoppers.add(stop);
  return () => {
    playbackStoppers.delete(stop);
  };
}

function pauseAllPlayback(): void {
  playbackStoppers.forEach((stop) => stop());
  document.querySelectorAll<HTMLMediaElement>('audio, video').forEach((element) => {
    if (!element.paused && !element.muted) element.pause();
  });
}





export function createSampleBuffer(analyser: AnalyserNode) {
  return new Float32Array(analyser.fftSize);
}

export type SampleBuffer = ReturnType<typeof createSampleBuffer>;


export function readRms(analyser: AnalyserNode, samples: SampleBuffer): number {
  analyser.getFloatTimeDomainData(samples);
  let sum = 0;
  for (let i = 0; i < samples.length; i += 1) {
    const sample = samples[i] ?? 0;
    sum += sample * sample;
  }
  return Math.sqrt(sum / samples.length);
}

export interface SilenceDetectorOptions {
  silenceMs: number;
  noSpeechMs: number;
  minSpeechRms: number;
}

const FLOOR_WINDOW_MS = 5_000;
const SPEECH_ONSET_MS = 150;
const SPEECH_OVER_FLOOR = 2;
const RELEASE_RATIO = 0.8;


export class SilenceDetector {
  private readonly options: SilenceDetectorOptions;
  private readonly recent: Array<{ at: number; rms: number }> = [];
  private startedAt: number | null = null;
  private loudSince: number | null = null;
  private quietSince: number | null = null;
  private peak = 0;
  private spoke = false;
  private signalSeen = false;

  constructor(options: SilenceDetectorOptions) {
    this.options = options;
  }

  get speechDetected(): boolean | null {
    return this.signalSeen ? this.spoke : null;
  }

  push(rms: number, now: number): 'continue' | 'silence' | 'no_speech' {
    this.startedAt ??= now;
    if (rms > 0) this.signalSeen = true;

    this.recent.push({ at: now, rms });
    while (this.recent[0] && now - this.recent[0].at > FLOOR_WINDOW_MS) this.recent.shift();

    let floor = Number.POSITIVE_INFINITY;
    for (const entry of this.recent) floor = Math.min(floor, entry.rms);

    let threshold = Math.max(this.options.minSpeechRms, floor * SPEECH_OVER_FLOOR);
    if (this.spoke) {
      threshold = Math.min(threshold, Math.max(this.options.minSpeechRms, this.peak * 0.5));
      threshold *= RELEASE_RATIO;
    }

    if (rms >= threshold) {
      this.quietSince = null;
      this.loudSince ??= now;
      if (now - this.loudSince >= SPEECH_ONSET_MS) this.spoke = true;
      if (this.spoke) this.peak = Math.max(this.peak, rms);
      return 'continue';
    }

    this.loudSince = null;
    if (this.spoke) {
      this.quietSince ??= now;
      return now - this.quietSince >= this.options.silenceMs ? 'silence' : 'continue';
    }
    if (this.signalSeen && now - this.startedAt >= this.options.noSpeechMs) return 'no_speech';
    return 'continue';
  }
}





const MIME_PREFERENCE = ['audio/webm;codecs=opus', 'audio/mp4'] as const;

export function isRecordingSupported(): boolean {
  return (
    typeof window !== 'undefined' &&
    typeof MediaRecorder !== 'undefined' &&
    typeof navigator.mediaDevices?.getUserMedia === 'function'
  );
}


export function pickMimeType(): string {
  if (typeof MediaRecorder === 'undefined') return '';
  return MIME_PREFERENCE.find((type) => MediaRecorder.isTypeSupported(type)) ?? '';
}

function toRecorderError(error: unknown): RecorderError {
  if (error instanceof RecorderError) return error;
  const name = error instanceof Error || error instanceof DOMException ? error.name : '';
  switch (name) {
    case 'NotAllowedError':
    case 'SecurityError':
      return new RecorderError('permission_denied', 'Microphone permission was not granted.');
    case 'NotFoundError':
    case 'OverconstrainedError':
      return new RecorderError('no_microphone', 'No microphone is available.');
    case 'NotReadableError':
    case 'AbortError':
      return new RecorderError('microphone_busy', 'Another app is using the microphone.');
    case 'NotSupportedError':
      return new RecorderError('unsupported', 'This browser cannot record audio.');
    default:
      return new RecorderError('failed', 'Recording could not be started.');
  }
}

interface Meter {
  analyser: AnalyserNode;
  dispose(): void;
}

function createMeter(context: AudioContext, stream: MediaStream): Meter | null {
  try {
    const source = context.createMediaStreamSource(stream);
    const analyser = context.createAnalyser();
    analyser.fftSize = FFT_SIZE;
    analyser.smoothingTimeConstant = 0;
    const mute = context.createGain();
    mute.gain.value = 0;
    source.connect(analyser);
    analyser.connect(mute);
    mute.connect(context.destination);
    return {
      analyser,
      dispose() {
        source.disconnect();
        analyser.disconnect();
        mute.disconnect();
      },
    };
  } catch {
    return null;
  }
}

let busy = false;

export function isRecording(): boolean {
  return busy;
}


export async function startRecording(
  options: RecorderOptions = {},
): Promise<RecordingHandle | null> {
  if (!isRecordingSupported()) {
    throw new RecorderError('unsupported', 'This browser cannot record audio.');
  }
  if (busy) throw new RecorderError('already_recording', 'A recording is already in progress.');
  busy = true;

  const context = unlockAudio();
  pauseAllPlayback();
  setAudioSession('play-and-record');

  let stream: MediaStream | null = null;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: { ideal: 1 },
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    if (options.signal?.aborted) {
      releaseMicrophone(stream);
      return null;
    }
    pauseAllPlayback();
    return beginCapture(stream, context, options);
  } catch (error) {
    releaseMicrophone(stream);
    throw toRecorderError(error);
  }
}

function releaseMicrophone(stream: MediaStream | null): void {
  stream?.getTracks().forEach((track) => track.stop());
  setAudioSession('playback');
  busy = false;
}

function beginCapture(
  stream: MediaStream,
  context: AudioContext | null,
  options: RecorderOptions,
): RecordingHandle {
  const maxDurationMs = Math.min(options.maxDurationMs ?? MAX_RECORDING_MS, MAX_RECORDING_MS);
  const maxBytes = Math.min(options.maxBytes ?? MAX_RECORDING_BYTES, MAX_RECORDING_BYTES);
  const autoStop = options.autoStop ?? true;

  const preferred = pickMimeType();
  const recorder = new MediaRecorder(stream, {
    ...(preferred ? { mimeType: preferred } : {}),
    audioBitsPerSecond: AUDIO_BITS_PER_SECOND,
  });

  const meter = context ? createMeter(context, stream) : null;
  const samples = meter ? createSampleBuffer(meter.analyser) : null;
  const detector = new SilenceDetector({
    silenceMs: options.silenceMs ?? SILENCE_STOP_MS,
    noSpeechMs: options.noSpeechMs ?? NO_SPEECH_STOP_MS,
    minSpeechRms: options.minSpeechRms ?? 0.012,
  });

  const chunks: Blob[] = [];
  let bytes = 0;
  let largestChunk = 0;
  let stopReason: StopReason = 'manual';
  let stopping = false;
  let cancelled = false;
  let stoppedAt = 0;
  let resolveResult: (value: RecordingResult | null) => void = () => undefined;
  let rejectResult: (reason: RecorderError) => void = () => undefined;

  const result = new Promise<RecordingResult | null>((resolve, reject) => {
    resolveResult = resolve;
    rejectResult = reject;
  });
  result.catch(() => undefined);

  const capturedAt = Date.now();
  const startedAt = performance.now();

  const finish = (reason: StopReason): void => {
    if (stopping) return;
    stopping = true;
    stopReason = reason;
    stoppedAt = performance.now();
    if (recorder.state !== 'inactive') recorder.stop();
  };

  const cancel = (): void => {
    cancelled = true;
    finish('manual');
  };

  const onHidden = (): void => {
    if (document.visibilityState === 'hidden') finish('interrupted');
  };
  const onTrackEnded = (): void => finish('interrupted');

  const timer = window.setInterval(() => {
    const now = performance.now();
    if (now - startedAt >= maxDurationMs) {
      finish('max_duration');
      return;
    }
    if (!meter || !samples || !context) return;
    if (context.state !== 'running') {
      void context.resume().catch(() => undefined);
      return;
    }
    const verdict = detector.push(readRms(meter.analyser, samples), now);
    if (autoStop && verdict !== 'continue') finish(verdict);
  }, METER_INTERVAL_MS);

  const cleanUp = (): void => {
    window.clearInterval(timer);
    document.removeEventListener('visibilitychange', onHidden);
    options.signal?.removeEventListener('abort', cancel);
    stream.getAudioTracks().forEach((track) => track.removeEventListener('ended', onTrackEnded));
    meter?.dispose();
    releaseMicrophone(stream);
  };

  recorder.addEventListener('dataavailable', (event) => {
    if (event.data.size === 0) return;
    chunks.push(event.data);
    bytes += event.data.size;
    largestChunk = Math.max(largestChunk, event.data.size);
    if (bytes + largestChunk * 2 >= maxBytes) finish('max_bytes');
  });

  recorder.addEventListener('error', () => finish('interrupted'));

  recorder.addEventListener('stop', () => {
    if (!stopping) {
      stopping = true;
      stopReason = 'interrupted';
      stoppedAt = performance.now();
    }
    cleanUp();
    if (cancelled) {
      resolveResult(null);
      return;
    }
    const mimeType = recorder.mimeType || preferred || chunks[0]?.type || 'audio/webm';
    const blob = new Blob(chunks, { type: mimeType });
    if (blob.size === 0) {
      rejectResult(new RecorderError('empty_recording', 'The microphone produced no audio.'));
    } else if (blob.size > maxBytes) {
      rejectResult(new RecorderError('too_large', 'The recording is over the size limit.'));
    } else {
      resolveResult({
        blob,
        mimeType,
        durationMs: Math.round(stoppedAt - startedAt),
        capturedAt,
        stopReason,
        speechDetected: detector.speechDetected,
      });
    }
  });

  document.addEventListener('visibilitychange', onHidden);
  options.signal?.addEventListener('abort', cancel);
  stream.getAudioTracks().forEach((track) => track.addEventListener('ended', onTrackEnded));

  try {
    recorder.start(TIMESLICE_MS);
  } catch (error) {
    cleanUp();
    throw error;
  }

  return {
    analyser: meter?.analyser ?? null,
    mimeType: recorder.mimeType || preferred,
    capturedAt,
    stop: () => finish('manual'),
    cancel,
    result,
  };
}
