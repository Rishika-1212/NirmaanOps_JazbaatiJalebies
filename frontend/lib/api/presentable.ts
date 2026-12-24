import { redactMoney } from '@/lib/offline/db';
import type { Role } from './types';

/**
 * The last gate between the server and the screen.
 *
 * 1. Rates, wages and cash are removed for everyone except the roles below.
 *    An unknown role is treated as one that may not see money.
 * 2. Accusatory phrases are never shown; the product reports differences
 *    between records and leaves the conclusion to a person.
 */
const MONEY_ROLES: ReadonlySet<string> = new Set([
  'OWNER',
  'PM',
  'PROJECT_MANAGER',
  'ACCOUNTANT',
  'ENGINEER',
  'SITE_ENGINEER',
]);

const MONEY_KEY = /(^|_)(inr|rate|rates|wage|wages|cash|cost|costs|price|prices|amount|payable|salary|pay)(_|$)/i;

const FORBIDDEN =
  /fraud(?:\s+detected)?|theft|stolen|payment\s+frozen|fake\s+location|proven\s+wastage/gi;
/** Someone's own words are marked as withheld rather than rewritten. */
const QUOTED_KEYS = new Set(['transcript', 'transcript_translation', 'text_spoken']);

export function canSeeMoney(role: Role | null | undefined): boolean {
  return role ? MONEY_ROLES.has(role) : false;
}

export function isMoneyField(name: string): boolean {
  return MONEY_KEY.test(name);
}

function emptied(value: unknown): unknown {
  return Array.isArray(value) ? [] : null;
}

function isMoneyRecord(record: Record<string, unknown>): boolean {
  return (
    record.unit === 'INR' ||
    (typeof record.field === 'string' && isMoneyField(record.field)) ||
    (typeof record.key === 'string' && isMoneyField(record.key))
  );
}

const FIGURE_KEYS = new Set([
  'value', 'before', 'after', 'default_value', 'saved_value', 'delta', 'delta_pct', 'series', 'result', 'min', 'max',
]);

export function presentable<T>(input: T, role: Role | null): T {
  const showMoney = canSeeMoney(role);
  const visit = (value: unknown, key: string): unknown => {
    if (typeof value === 'string') {
      const safe = value.replace(FORBIDDEN, QUOTED_KEYS.has(key) ? '[…]' : 'needs review');
      // Links and hashes contain digit runs that are not sentences.
      return showMoney || /(_url|_at|_ids?|_hash|_key|^ids?|^href)$/.test(key) ? safe : redactMoney(safe);
    }
    if (Array.isArray(value)) return value.map((item) => visit(item, key));
    if (value && typeof value === 'object') {
      const record = value as Record<string, unknown>;
      const hideFigures = !showMoney && isMoneyRecord(record);
      const output: Record<string, unknown> = {};
      for (const [name, child] of Object.entries(record)) {
        if (name === 'headers') {
          // Signed upload headers must reach the object store byte for byte.
          output[name] = child;
          continue;
        }
        const hide = !showMoney && (isMoneyField(name) || (hideFigures && FIGURE_KEYS.has(name)));
        output[name] = hide ? emptied(child) : visit(child, name);
      }
      if (hideFigures) output.redacted = true;
      return output;
    }
    return value;
  };
  return visit(input, '') as T;
}
