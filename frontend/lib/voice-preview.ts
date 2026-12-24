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
