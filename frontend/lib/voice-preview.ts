import { ApiError, apiRequest } from "@/lib/api/client";

/**
 * A small rule-based reader for the public voice preview. It runs in the
 * browser and only understands bag and worker counts; the product's own parser
 * lives in the backend.
 */
export type BagMovement = "in" | "used" | "left" | "unknown";
export type SpokenLang = "mr" | "hi" | "en";

export type PreviewEntry =
  | { kind: "bags"; count: number; movement: BagMovement }
  | { kind: "workers"; count: number };

export const SPEECH_TAG: Record<SpokenLang, string> = { mr: "mr-IN", hi: "hi-IN", en: "en-IN" };

const NUMBER_WORDS: Record<string, number> = {
  दहा: 10, दस: 10, das: 10, ten: 10,
  बारा: 12, बारह: 12, barah: 12, bara: 12, twelve: 12,
  पंधरा: 15, पंद्रह: 15, pandrah: 15, fifteen: 15,
  वीस: 20, बीस: 20, bees: 20, twenty: 20,
  पंचवीस: 25, पच्चीस: 25, pachees: 25,
  तीस: 30, tees: 30, thirty: 30,
  चाळीस: 40, चालीस: 40, chalees: 40, forty: 40,
  पन्नास: 50, पचास: 50, pachaas: 50, fifty: 50,
  शंभर: 100, सौ: 100, hundred: 100,
};

const BAGS = /^(गोण|बोर|पोत|बैग|बॅग|bags?$|bori|goni|gunny)/;
const WORKERS = /^(मजूर|मजुर|मज़दूर|मजदूर|कामगार|लेबर|workers?$|labou?r|mazdoor|majdoor|majur)/;

const MOVEMENTS: ReadonlyArray<[Exclude<BagMovement, "unknown">, RegExp]> = [
  ["left", /^(शिल्लक|उरल|बच|बाकी|left|remaining|balance|bach|baaki|baki|shillak)/],
  // Not लागतील or लगेंगी, which mean "will be needed".
  ["used", /^(वापर|लग(?!ें)|लाग(?!त)|खर्च|इस्तेमाल|used|consumed|lagi|lage$|laga$|istemal|vapar)/],
  ["in", /^(आल|आई|आए|आय|मिल|received|arrived|came|delivered|aaya|aayi|aaye|aali|aale)/],
];

function tokenise(text: string): string[] {
  return text
    .normalize("NFC")
    .toLowerCase()
    .replace(/[०-९]/g, (digit) => String(digit.charCodeAt(0) - 0x0966))
    .replace(/(\d),(?=\d)/g, "$1")
    .replace(/(\d)(?=[^\d\s.])/g, "$1 ")
    .split(/[\s,.·।;:!?]+/)
    .filter(Boolean);
}

function toNumber(token: string): number | null {
  if (/^\d{1,5}$/.test(token)) return Number(token);
  return NUMBER_WORDS[token] ?? null;
}

export function parseSiteUpdate(text: string): PreviewEntry[] {
  const tokens = tokenise(text);
  const starts = tokens.flatMap((token, index) => (toNumber(token) === null ? [] : [index]));

  const entries: PreviewEntry[] = [];
  starts.forEach((start, index) => {
    const count = toNumber(tokens[start] ?? "") ?? 0;
    // Everything up to the next number belongs to this one.
    const phrase = tokens.slice(start + 1, starts[index + 1]);
    if (phrase.some((word) => WORKERS.test(word))) {
      entries.push({ kind: "workers", count });
      return;
    }
    const movement = MOVEMENTS.find(([, pattern]) => phrase.some((word) => pattern.test(word)))?.[0];
    const named = phrase.some((word) => BAGS.test(word));
    // "29 bags used, 26 left": the second count is still about bags.
    const implied = movement !== undefined && entries.at(-1)?.kind === "bags";
    if (named || implied) entries.push({ kind: "bags", count, movement: movement ?? "unknown" });
  });
  return entries;
}

/* Browser speech APIs. Recognition is missing from TypeScript's DOM types. */

interface RecognitionResultEvent {
  results: ArrayLike<ArrayLike<{ transcript: string }>>;
}

export interface Recognition {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((event: RecognitionResultEvent) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

type RecognitionConstructor = new () => Recognition;

export function createRecognition(): Recognition | null {
  const scope = window as unknown as {
    SpeechRecognition?: RecognitionConstructor;
    webkitSpeechRecognition?: RecognitionConstructor;
  };
  const Constructor = scope.SpeechRecognition ?? scope.webkitSpeechRecognition;
  return Constructor ? new Constructor() : null;
}

/** Speaks only when the device has a voice for the language; a wrong accent is worse than silence. */
export function speak(text: string, languageTag: string): void {
  if (!("speechSynthesis" in window)) return;
  const base = languageTag.split("-")[0] ?? languageTag;
  const voice = window.speechSynthesis
    .getVoices()
    .find((candidate) => candidate.lang.replace("_", "-").toLowerCase().startsWith(base));
  if (!voice) return;
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.voice = voice;
  utterance.lang = voice.lang;
  window.speechSynthesis.speak(utterance);
}

export function stopSpeaking(): void {
  if ("speechSynthesis" in window) window.speechSynthesis.cancel();
}

export interface RecordedAudio {
  blob: Blob;
  mimeType: string;
  durationMs: number;
}

const PREFERRED_AUDIO_MIME_TYPES = [
  'audio/webm;codecs=opus',
  'audio/webm',
  'audio/mp4',
  'audio/ogg;codecs=opus',
  'audio/ogg',
] as const;

export function selectSupportedAudioMimeType(): string {
  if (typeof MediaRecorder === 'undefined') return '';
  for (const mime of PREFERRED_AUDIO_MIME_TYPES) {
    if (MediaRecorder.isTypeSupported(mime)) return mime;
  }
  return '';
}

export interface AudioRecorderHandle {
  stop: () => Promise<RecordedAudio>;
  cancel: () => void;
  mimeType: string;
}

/**
 * Captures microphone audio via MediaRecorder for backend multimodal transcription.
 * Browser SpeechRecognition is never used as an authoritative transaction source.
 */
export async function startAudioRecording(): Promise<AudioRecorderHandle> {
  if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
    throw new DOMException('This browser cannot record audio.', 'NotSupportedError');
  }
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: {
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
    },
  });
  const mimeType = selectSupportedAudioMimeType();
  const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
  const chunks: BlobPart[] = [];
  const startedAt = Date.now();

  recorder.ondataavailable = (event: BlobEvent) => {
    if (event.data && event.data.size > 0) chunks.push(event.data);
  };

  recorder.start(250);

  return {
    mimeType: recorder.mimeType || mimeType || 'audio/webm',
    stop: () =>
      new Promise<RecordedAudio>((resolve, reject) => {
        recorder.onerror = () => {
          stream.getTracks().forEach((t) => t.stop());
          reject(new Error('Audio recording failed.'));
        };
        recorder.onstop = () => {
          stream.getTracks().forEach((t) => t.stop());
          const finalMime = recorder.mimeType || mimeType || 'audio/webm';
          resolve({
            blob: new Blob(chunks, { type: finalMime }),
            mimeType: finalMime,
            durationMs: Date.now() - startedAt,
          });
        };
        if (recorder.state !== 'inactive') recorder.stop();
      }),
    cancel: () => {
      if (recorder.state !== 'inactive') recorder.stop();
      stream.getTracks().forEach((t) => t.stop());
    },
  };
}

/** What the server did with one recording. Only it reads quantities; the browser just shows them. */
export interface VoiceTurn {
  transcript: string;
  /** The interpreted entry read back as a question, or a request to say it again. */
  reply: string;
  action: { id: string; command: string; expiresAt: string } | null;
  simulated: boolean;
}

interface TurnResponse {
  turn: { text: string };
  user_turn: { text: string };
  pending_action: { id: string; command: string; expires_at: string } | null;
  ai_mode: 'live' | 'replay' | null;
}

/** The server refuses recordings over 30 seconds; stopping early leaves room for the last chunk. */
export const MAX_VOICE_SECONDS = 28;
/** Reading a recording may take a retry and a repair at the provider. */
const TURN_TIMEOUT_MS = 90_000;
const UPLOAD_TIMEOUT_MS = 60_000;

async function voiceConversation(key: string): Promise<string> {
  // Only a voice conversation will do: its channel is what the audit trail records.
  const { items } = await apiRequest<{ items: Array<{ id: string; channel: string }> }>(
    '/conversations', { query: { limit: 50 } },
  );
  const existing = items.find((item) => item.channel === 'voice');
  if (existing) return existing.id;
  const created = await apiRequest<{ id: string }>('/conversations', {
    method: 'POST', body: { channel: 'voice' }, idempotencyKey: `${key}-conversation`,
  });
  return created.id;
}

async function putAudio(url: string, headers: Record<string, string>, blob: Blob): Promise<void> {
  let response: Response;
  try {
    // The signed link is the permission; the access token must not reach the object store.
    response = await fetch(url, {
      method: 'PUT', headers, body: blob, credentials: 'omit',
      signal: AbortSignal.timeout(UPLOAD_TIMEOUT_MS),
    });
  } catch (cause) {
    throw new ApiError({ status: 0, fallback: 'network', cause });
  }
  if (!response.ok) throw new ApiError(response.status, 'upload_failed');
}

/**
 * Uploads one recording and asks the server what it means. Nothing is recorded in the books:
 * the answer is at most a draft. Send the same `key` when retrying the same recording, so a
 * lost reply can never create a second draft.
 */
export async function sendVoiceTurn(audio: RecordedAudio, key: string): Promise<VoiceTurn> {
  const mime = (audio.mimeType.split(';')[0] || 'audio/webm').trim().toLowerCase();
  const conversationId = await voiceConversation(key);
  const upload = await apiRequest<{ media_id: string; upload_url: string; headers: Record<string, string> }>(
    '/media/uploads',
    { method: 'POST', body: { kind: 'AUDIO', mime, size: audio.blob.size }, idempotencyKey: `${key}-start` },
  );
  await putAudio(upload.upload_url, upload.headers, audio.blob);
  await apiRequest(`/media/${upload.media_id}/complete`, { method: 'POST', idempotencyKey: `${key}-complete` });
  const result = await apiRequest<TurnResponse>(`/conversations/${conversationId}/turns`, {
    method: 'POST',
    body: { media_id: upload.media_id, duration_ms: Math.max(1, Math.round(audio.durationMs)) },
    idempotencyKey: `${key}-turn`,
    timeoutMs: TURN_TIMEOUT_MS,
  });
  const draft = result.pending_action;
  return {
    transcript: result.user_turn.text,
    reply: result.turn.text,
    action: draft && { id: draft.id, command: draft.command, expiresAt: draft.expires_at },
    simulated: result.ai_mode === 'replay',
  };
}

/** One draft has one answer of each kind, so its id is the key: every retry is the same request. */
export async function answerVoiceAction(id: string, answer: 'confirm' | 'cancel'): Promise<void> {
  await apiRequest(`/pending-actions/${id}/${answer}`, {
    method: 'POST', idempotencyKey: `voice-${answer}-${id}`,
  });
}
