import type { Locale } from "./api/types";

/** Sites run on Indian time wherever the reader's laptop is. */
const TIME_ZONE = "Asia/Kolkata";
const TAG: Record<Locale, string> = {
  en: "en-IN",
  mr: "mr-IN-u-nu-latn",
  hi: "hi-IN-u-nu-latn",
};

const rupees = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 0,
});
const quantity = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 1 });

/** ₹1,71,380. With `signed`, +₹11,200 and −₹53,220 (true minus sign). */
export function formatINR(amount: number, options: { signed?: boolean } = {}): string {
  const rounded = Math.round(amount);
  const sign = rounded < 0 ? "−" : options.signed && rounded > 0 ? "+" : "";
  return `${sign}${rupees.format(Math.abs(rounded))}`;
}

/** ₹1.71L. Truncated, so a cash buffer is never overstated. */
export function formatLakh(amount: number): string {
  return `₹${(Math.trunc(amount / 1_000) / 100).toFixed(2)}L`;
}

export function formatQty(value: number): string {
  return quantity.format(value);
}

const trim = (value: number): string => value.toFixed(2).replace(/\.?0+$/, "");

export function formatInr(value: number, compact = false): string {
  const sign = value < 0 ? "−" : "";
  const size = Math.abs(value);
  if (compact && size >= 1e7) return `${sign}₹${trim(size / 1e7)}Cr`;
  if (compact && size >= 1e5) return `${sign}₹${trim(size / 1e5)}L`;
  return `${sign}₹${new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 }).format(size)}`;
}

export function formatNumber(value: number): string {
  if (!Number.isFinite(value)) return '–';
  return new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 }).format(value);
}

/** The unit is returned apart when it reads better as a small label. */
export function formatValue(
  value: number,
  unit: string,
  compact = false,
): { text: string; unit: string | null } {
  if (unit === "INR") return { text: formatInr(value, compact), unit: null };
  if (unit === "PERCENT") return { text: `${formatNumber(value)}%`, unit: null };
  if (unit === "COUNT") return { text: formatNumber(value), unit: null };
  return { text: formatNumber(value), unit: unit === "DAYS" ? "days" : unit };
}

function parse(value: string): Date | null {
  const date = new Date(/^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T00:00:00+05:30` : value);
  return Number.isNaN(date.getTime()) ? null : date;
}

export function formatDate(
  value: string | null | undefined,
  locale: Locale,
  withWeekday = false,
): string | null {
  const date = value ? parse(value) : null;
  if (!date) return null;
  return new Intl.DateTimeFormat(TAG[locale], {
    day: "numeric",
    month: "short",
    timeZone: TIME_ZONE,
    ...(withWeekday ? { weekday: "short" } : {}),
  }).format(date);
}

export function formatDateTime(
  value: string | null | undefined,
  locale: Locale,
): string | null {
  const date = value ? parse(value) : null;
  if (!date) return null;
  return new Intl.DateTimeFormat(TAG[locale], {
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
    timeZone: TIME_ZONE,
  }).format(date);
}

const dayKey = (date: Date): string =>
  new Intl.DateTimeFormat("en-CA", { timeZone: TIME_ZONE }).format(date);

/** The time alone for today, otherwise the date as well. */
export function formatMoment(
  value: string | null | undefined,
  locale: Locale,
): string | null {
  const date = value ? parse(value) : null;
  if (!date) return null;
  if (dayKey(date) !== dayKey(new Date())) return formatDateTime(value, locale);
  return new Intl.DateTimeFormat(TAG[locale], {
    hour: "numeric",
    minute: "2-digit",
    timeZone: TIME_ZONE,
  }).format(date);
}

/** Round axis marks that always include zero. */
export function niceTicks(values: readonly number[], count: number): number[] {
  const low = Math.min(0, ...values);
  const high = Math.max(0, ...values);
  if (low === high) return [0, 1];
  const rough = (high - low) / count;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = ([1, 2, 2.5, 5, 10].find((factor) => factor * power >= rough) ?? 10) * power;
  const first = Math.floor(low / step);
  const last = Math.ceil(high / step);
  return Array.from({ length: last - first + 1 }, (_, index) => (first + index) * step);
}

/** Turns `POSSIBLE_DUPLICATE` into "Possible duplicate" for codes with no label. */
export function humanise(code: string): string {
  const words = code.replace(/[_-]+/g, " ").trim().toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}
