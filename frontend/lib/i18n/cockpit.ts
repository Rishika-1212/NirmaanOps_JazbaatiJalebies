import type { Locale } from '@/lib/api/types';
import { TRANSLATIONS } from './cockpit.messages';

export type TranslateValues = Record<string, string | number>;

export function translate(text: string, locale: Locale, values?: TranslateValues): string {
  const entry = Object.hasOwn(TRANSLATIONS, text) ? TRANSLATIONS[text] : undefined;
  const template = locale === 'mr' ? (entry?.[0] ?? text) : locale === 'hi' ? (entry?.[1] ?? text) : text;
  if (!values) return template;
  return template.replace(/\{(\w+)\}/g, (match, name: string) => String(values[name] ?? match));
}
