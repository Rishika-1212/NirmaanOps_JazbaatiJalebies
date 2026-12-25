/**
 * Spoken guidance for /field, with three channels tried in order:
 *   1. a recorded file at /public/prompts/{mr,hi,en}/{id}.mp3
 *   2. the browser's speech synthesis, if it has a suitable voice
 *   3. the on-screen card alone, held long enough to be read
 *
 * Every call resolves; none rejects. `completedAt` is what a read-back card
 * stores as `readback_done_at`, and it is `null` if playback was cut short.
 */

import { getAudioContext, onBeforeRecording, setAudioSession } from './recorder';

export type VoiceLocale = 'mr' | 'hi' | 'en';

const PROMPTS = {
  tap_to_speak: {
    mr: 'बटण दाबा आणि बोला.',
    hi: 'बटन दबाइए और बोलिए।',
    en: 'Tap the button and speak.',
  },
  not_heard: {
    mr: 'आवाज ऐकू आली नाही. पुन्हा बोला.',
    hi: 'आवाज़ सुनाई नहीं दी। फिर से बोलिए।',
    en: 'I could not hear you. Please speak again.',
  },
  microphone_off: {
    mr: 'माइक बंद आहे. कीपॅड वापरा.',
    hi: 'माइक बंद है। कीपैड इस्तेमाल कीजिए।',
    en: 'The microphone is off. Please use the keypad.',
  },
  is_this_right: {
    mr: 'हे बरोबर आहे का?',
    hi: 'क्या यह सही है?',
    en: 'Is this right?',
  },
  what_next: {
    mr: 'पुढे काय करायचे?',
    hi: 'आगे क्या करना है?',
    en: 'What next?',
  },
  saved_on_phone: {
    mr: 'फोनमध्ये जतन केले आहे. नेटवर्क आल्यावर पाठवू.',
    hi: 'फ़ोन में सेव है। नेटवर्क आने पर भेजेंगे।',
    en: 'Saved on this phone. It will be sent when there is a network.',
  },
  recorded_centrally: {
    mr: 'झाले. कार्यालयात नोंद झाली आहे.',
    hi: 'हो गया। दफ़्तर में दर्ज है।',
    en: 'Done. This is recorded at the office.',
  },
  needs_attention: {
    mr: 'याकडे लक्ष द्यावे लागेल. कार्ड बघा.',
    hi: 'इस पर ध्यान देना होगा। कार्ड देखिए।',
    en: 'This needs attention. Please look at the card.',
  },
  unsynced_before_sign_out: {
    mr: 'काही नोंदी अजून पाठवलेल्या नाहीत. आधी नेटवर्क मिळू द्या.',
    hi: 'कुछ एंट्री अभी भेजी नहीं गई हैं। पहले नेटवर्क आने दीजिए।',
    en: 'Some entries have not been sent yet. Please wait for a network first.',
  },
  camera_show_edges: {
    mr: 'पूर्ण कागद दिसू द्या.',
    hi: 'पूरा कागज़ दिखाइए।',
    en: 'Show the whole page.',
  },
  camera_more_light: {
    mr: 'जास्त उजेडात या.',
    hi: 'ज़्यादा रोशनी में आइए।',
    en: 'Move to brighter light.',
  },
  camera_less_glare: {
    mr: 'कागदावर चमक येते आहे. फोन थोडा तिरका करा.',
    hi: 'कागज़ पर चमक आ रही है। फ़ोन थोड़ा तिरछा कीजिए।',
    en: 'There is glare on the page. Tilt the phone a little.',
  },
  camera_hold_still: {
    mr: 'फोन स्थिर धरा.',
    hi: 'फ़ोन स्थिर रखिए।',
    en: 'Hold the phone still.',
  },
} as const satisfies Record<string, Record<VoiceLocale, string>>;

export type PromptId = keyof typeof PROMPTS;
/** Every prompt that may be spoken without proof of a central commit. */
export type OpenPromptId = Exclude<PromptId, 'recorded_centrally'>;

export type PlaybackChannel = 'recording' | 'speech' | 'card';

export interface PlaybackOutcome {
  channel: PlaybackChannel;
  /** Epoch milliseconds when the message finished, or `null` if interrupted. */
  completedAt: number | null;
}

export interface PlaybackOptions {
  /** Voice speed preference, clamped to 0.7..1.4. */
  rate?: number;
}

export interface PlaybackState {
  playing: boolean;
  channel: PlaybackChannel | null;
}

const FETCH_TIMEOUT_MS = 2_500;
const VOICE_LIST_TIMEOUT_MS = 1_000;
const SPEECH_START_TIMEOUT_MS = 2_500;
const MAX_DECODED_BUFFERS = 24;

export function promptText(id: PromptId, locale: VoiceLocale): string {
  return PROMPTS[id][locale];
}

export function promptUrl(id: PromptId, locale: VoiceLocale): string {
  return `/prompts/${locale}/${id}.mp3`;
}

/* -------------------------------------------------------------------------- */
/* Playback state                                                             */
/* -------------------------------------------------------------------------- */

const IDLE_STATE: PlaybackState = { playing: false, channel: null };
let state: PlaybackState = IDLE_STATE;
const stateListeners = new Set<() => void>();

function setState(next: PlaybackState): void {
  if (next.playing === state.playing && next.channel === state.channel) return;
  state = next;
  stateListeners.forEach((listener) => listener());
}

/** Pair with `getPlaybackState` in `useSyncExternalStore`. */
export function subscribePlayback(listener: () => void): () => void {
  stateListeners.add(listener);
  return () => {
    stateListeners.delete(listener);
  };
}

export function getPlaybackState(): PlaybackState {
  return state;
}

export function getServerPlaybackState(): PlaybackState {
  return IDLE_STATE;
}

let playbackAnalyser: AnalyserNode | null = null;

/** Levels of recorded prompts, so the orb can move with the reply. */
export function getPlaybackAnalyser(): AnalyserNode | null {
  const context = getAudioContext();
  if (!context) return null;
  if (!playbackAnalyser || playbackAnalyser.context !== context) {
    playbackAnalyser = context.createAnalyser();
    playbackAnalyser.fftSize = 1024;
    playbackAnalyser.connect(context.destination);
  }
  return playbackAnalyser;
}

/* -------------------------------------------------------------------------- */
/* One message at a time                                                      */
/* -------------------------------------------------------------------------- */

let current: AbortController | null = null;

export function stopPlayback(): void {
  current?.abort();
  current = null;
  if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
    window.speechSynthesis.cancel();
  }
  setState(IDLE_STATE);
}

onBeforeRecording(stopPlayback);

type ChannelResult = 'done' | 'interrupted' | 'unavailable';

interface Message {
  text: string;
  locale: VoiceLocale;
  url: string | null;
}

async function play(message: Message, options: PlaybackOptions): Promise<PlaybackOutcome> {
  if (typeof window === 'undefined') return { channel: 'card', completedAt: null };
  stopPlayback();
  const controller = new AbortController();
  current = controller;
  const { signal } = controller;
  const rate = Math.min(1.4, Math.max(0.7, options.rate ?? 1));
  setAudioSession('playback');

  const attempts: Array<[PlaybackChannel, () => Promise<ChannelResult>]> = [
    ['speech', () => playSpeech(message.text, message.locale, rate, signal)],
    ['card', () => holdCard(message.text, signal)],
  ];
  const { url } = message;
  if (url) attempts.unshift(['recording', () => playRecording(url, rate, signal)]);

  let outcome: PlaybackOutcome = { channel: 'card', completedAt: null };
  for (const [channel, attempt] of attempts) {
    const result = await attempt().catch((): ChannelResult => 'unavailable');
    if (signal.aborted || result === 'interrupted') {
      outcome = { channel, completedAt: null };
      break;
    }
    if (result === 'done') {
      outcome = { channel, completedAt: Date.now() };
      break;
    }
  }
  if (current === controller) {
    current = null;
    setState(IDLE_STATE);
  }
  return outcome;
}

/** Plays a fixed prompt. The "done" prompt has its own function below. */
export function playPrompt(
  id: OpenPromptId,
  locale: VoiceLocale,
  options: PlaybackOptions = {},
): Promise<PlaybackOutcome> {
  if ((id as PromptId) === 'recorded_centrally') {
    throw new Error('Use announceCommitted() with a COMMITTED receipt.');
  }
  return play({ text: promptText(id, locale), locale, url: promptUrl(id, locale) }, options);
}

/**
 * The only way to say "Ho gaya". The server state is checked at run time as
 * well as by the compiler, because it usually arrives as unvalidated JSON.
 */
export function announceCommitted(
  receipt: { state: 'COMMITTED' },
  locale: VoiceLocale,
  options: PlaybackOptions = {},
): Promise<PlaybackOutcome> {
  if (receipt.state !== 'COMMITTED') {
    throw new Error('Cannot announce completion before the server reports COMMITTED.');
  }
  return play(
    {
      text: promptText('recorded_centrally', locale),
      locale,
      url: promptUrl('recorded_centrally', locale),
    },
    options,
  );
}

/** Reads back a server-composed sentence, using its audio when supplied. */
export function playReadBack(
  readBack: { text: string; audioUrl?: string | null },
  locale: VoiceLocale,
  options: PlaybackOptions = {},
): Promise<PlaybackOutcome> {
  return play({ text: readBack.text, locale, url: readBack.audioUrl ?? null }, options);
}

/* -------------------------------------------------------------------------- */
/* Channel 1: recorded audio                                                  */
/* -------------------------------------------------------------------------- */

const decoded = new Map<string, AudioBuffer>();
const missing = new Set<string>();

async function loadBuffer(url: string, context: AudioContext): Promise<AudioBuffer | null> {
  const cached = decoded.get(url);
  if (cached) return cached;
  if (missing.has(url)) return null;

  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
  try {
    const response = await fetch(url, { signal: controller.signal });
    if (response.status === 404) missing.add(url);
    if (!response.ok) return null;
    const buffer = await context.decodeAudioData(await response.arrayBuffer());
    if (decoded.size >= MAX_DECODED_BUFFERS) {
      const oldest = decoded.keys().next();
      if (!oldest.done) decoded.delete(oldest.value);
    }
    decoded.set(url, buffer);
    return buffer;
  } catch {
    return null;
  } finally {
    window.clearTimeout(timer);
  }
}

async function contextIsRunning(context: AudioContext): Promise<boolean> {
  if (context.state === 'running') return true;
  // Before the first tap resume() may stay pending forever, so bound the wait.
  await Promise.race([context.resume().catch(() => undefined), delay(300)]);
  return (context.state as AudioContextState) === 'running';
}

async function playRecording(
  url: string,
  rate: number,
  signal: AbortSignal,
): Promise<ChannelResult> {
  const context = getAudioContext();
  if (!context || !(await contextIsRunning(context))) return 'unavailable';
  const buffer = await loadBuffer(url, context);
  if (signal.aborted) return 'interrupted';
  if (!buffer) return 'unavailable';

  return new Promise<ChannelResult>((resolve) => {
    const source = context.createBufferSource();
    source.buffer = buffer;
    source.playbackRate.value = rate;
    source.connect(getPlaybackAnalyser() ?? context.destination);

    let settled = false;
    const settle = (result: ChannelResult): void => {
      if (settled) return;
      settled = true;
      window.clearTimeout(watchdog);
      signal.removeEventListener('abort', onAbort);
      source.disconnect();
      resolve(result);
    };
    const onAbort = (): void => {
      try {
        source.stop();
      } catch {
        // Already stopped.
      }
      settle('interrupted');
    };
    // If the system suspends audio midway, `ended` never fires.
    const watchdog = window.setTimeout(
      () => settle('unavailable'),
      (buffer.duration / rate) * 1000 + 2_000,
    );
    source.addEventListener('ended', () => settle('done'));
    signal.addEventListener('abort', onAbort);
    setState({ playing: true, channel: 'recording' });
    source.start();
  });
}

/** Warms the prompts a screen is about to need. Missing files are ignored. */
export async function preloadPrompts(ids: readonly PromptId[], locale: VoiceLocale): Promise<void> {
  const context = getAudioContext();
  if (!context) return;
  await Promise.all(ids.map((id) => loadBuffer(promptUrl(id, locale), context)));
}

/* -------------------------------------------------------------------------- */
/* Channel 2: speech synthesis                                                */
/* -------------------------------------------------------------------------- */

/**
 * Many phones ship no Marathi voice. A Hindi voice reads the same script and is
 * understood; an English voice skips Devanagari, so it is never substituted.
 */
const VOICE_LANGUAGES: Record<VoiceLocale, readonly string[]> = {
  mr: ['mr', 'hi'],
  hi: ['hi'],
  en: ['en'],
};
const REGION: Record<string, string> = { mr: 'mr-IN', hi: 'hi-IN', en: 'en-IN' };

async function loadVoices(): Promise<SpeechSynthesisVoice[]> {
  const synth = window.speechSynthesis;
  const ready = synth.getVoices();
  if (ready.length > 0) return ready;
  await Promise.race([
    new Promise<void>((resolve) => {
      synth.addEventListener?.('voiceschanged', () => resolve(), { once: true });
    }),
    delay(VOICE_LIST_TIMEOUT_MS),
  ]);
  return synth.getVoices();
}

function chooseVoice(
  voices: readonly SpeechSynthesisVoice[],
  locale: VoiceLocale,
): SpeechSynthesisVoice | null {
  for (const language of VOICE_LANGUAGES[locale]) {
    const matches = voices.filter(
      (voice) => voice.lang.toLowerCase().split(/[-_]/)[0] === language,
    );
    const best =
      matches.find((v) => v.lang.replace('_', '-') === REGION[language] && v.localService) ??
      matches.find((v) => v.lang.replace('_', '-') === REGION[language]) ??
      matches[0];
    if (best) return best;
  }
  return null;
}

async function playSpeech(
  text: string,
  locale: VoiceLocale,
  rate: number,
  signal: AbortSignal,
): Promise<ChannelResult> {
  if (!('speechSynthesis' in window) || typeof SpeechSynthesisUtterance === 'undefined') {
    return 'unavailable';
  }
  const voice = chooseVoice(await loadVoices(), locale);
  if (signal.aborted) return 'interrupted';
  if (!voice) return 'unavailable';

  const synth = window.speechSynthesis;
  return new Promise<ChannelResult>((resolve) => {
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.voice = voice;
    utterance.lang = voice.lang;
    utterance.rate = rate;

    let settled = false;
    let watchdog = 0;
    const settle = (result: ChannelResult): void => {
      if (settled) return;
      settled = true;
      window.clearTimeout(watchdog);
      signal.removeEventListener('abort', onAbort);
      if (result !== 'done') synth.cancel();
      resolve(result);
    };
    const onAbort = (): void => settle('interrupted');

    // Some engines accept an utterance and then never report anything.
    watchdog = window.setTimeout(() => settle('unavailable'), SPEECH_START_TIMEOUT_MS);
    utterance.onstart = () => {
      window.clearTimeout(watchdog);
      watchdog = window.setTimeout(
        () => settle('unavailable'),
        (text.length * 160) / rate + 5_000,
      );
      setState({ playing: true, channel: 'speech' });
    };
    utterance.onend = () => settle('done');
    utterance.onerror = () => settle(signal.aborted ? 'interrupted' : 'unavailable');
    signal.addEventListener('abort', onAbort);
    synth.speak(utterance);
  });
}

/* -------------------------------------------------------------------------- */
/* Channel 3: the card                                                        */
/* -------------------------------------------------------------------------- */

/** Time a slow reader needs; the read-back buttons stay disabled for this long. */
export function cardReadingMs(text: string): number {
  const words = text.trim().split(/\s+/).length;
  return Math.min(12_000, Math.max(1_500, words * 450));
}

function holdCard(text: string, signal: AbortSignal): Promise<ChannelResult> {
  setState({ playing: false, channel: 'card' });
  return new Promise<ChannelResult>((resolve) => {
    const onAbort = (): void => {
      window.clearTimeout(timer);
      resolve('interrupted');
    };
    const timer = window.setTimeout(() => {
      signal.removeEventListener('abort', onAbort);
      resolve('done');
    }, cardReadingMs(text));
    signal.addEventListener('abort', onAbort, { once: true });
  });
}

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, ms);
  });
}
