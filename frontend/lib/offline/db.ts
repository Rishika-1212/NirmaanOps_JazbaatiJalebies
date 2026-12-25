/**
 * Drafts kept on the phone until the server has them.
 *
 * - RAW: photo and/or audio the server still has to interpret.
 * - STRUCTURED: fields the user has heard read back and confirmed.
 *
 * Rates, wages and cash never reach this database. Structured fields are copied
 * through an allowlist, free text has currency amounts removed, and server
 * error text is reduced to a code. Drafts belong to one user, because site
 * phones are shared, and are erased seven days after capture.
 */

export const DRAFT_TTL_MS = 7 * 24 * 60 * 60 * 1000;

const DB_NAME = 'nirmaanops-field';
const DB_VERSION = 1;
const CHANNEL_NAME = 'nirmaanops-drafts';

export type DraftKind = 'RAW' | 'STRUCTURED';

/** The four states SyncStrip shows; there is no optimistic "done". */
export type DraftStatus =
  | 'SAVED_ON_PHONE'
  | 'WAITING_TO_SYNC'
  | 'RECORDED_CENTRALLY'
  | 'NEEDS_ATTENTION';

export type DraftLocale = 'mr' | 'hi' | 'en';
export type AttachmentRole = 'photo' | 'audio';

export interface StructuredFields {
  event_type: string;
  site_id?: string;
  from_site_id?: string;
  to_site_id?: string;
  task_id?: string;
  spec_id?: string;
  case_id?: string;
  purchase_order_id?: string;
  receipt_id?: string;
  vendor_id?: string;
  vendor_label?: string;
  material_id?: string;
  material_label?: string;
  quantity?: number;
  unit_code?: string;
  pack_quantity?: number;
  pack_unit?: string;
  worker_ids?: string[];
  headcount?: number;
  hours?: number;
  progress_percent?: number;
  note?: string;
}

export interface DraftProblem {
  /** Machine-readable code only; server prose is never stored. */
  code: string;
  http_status: number | null;
  at: number;
}

export interface DraftAttachment {
  id: string;
  role: AttachmentRole;
  content_type: string;
  size_bytes: number;
  /** Lowercase hex SHA-256 of the bytes. */
  sha256: string;
  captured_at: number;
  duration_ms: number | null;
  /** Set once the object store has accepted the bytes. */
  object_key: string | null;
}

interface DraftBase {
  id: string;
  owner_id: string;
  idempotency_key: string;
  status: DraftStatus;
  locale: DraftLocale;
  site_id: string | null;
  created_at: number;
  updated_at: number;
  expires_at: number;
  attempt_count: number;
  next_attempt_at: number;
  problem: DraftProblem | null;
  /** The server's id for this draft, once it has acknowledged it. */
  server_ref: string | null;
  committed_at: number | null;
  attachments: DraftAttachment[];
}

export interface RawDraft extends DraftBase {
  kind: 'RAW';
}

export interface StructuredDraft extends DraftBase {
  kind: 'STRUCTURED';
  fields: StructuredFields;
  readback_done_at: number | null;
  confirmed_at: number | null;
  expected_version: number | null;
}

export type Draft = RawDraft | StructuredDraft;

export interface NewAttachment {
  role: AttachmentRole;
  blob: Blob;
  captured_at?: number;
  duration_ms?: number;
}

interface NewDraftBase {
  owner_id: string;
  locale: DraftLocale;
  site_id?: string | null;
  attachments?: readonly NewAttachment[];
}

export type NewDraft =
  | (NewDraftBase & { kind: 'RAW' })
  | (NewDraftBase & {
      kind: 'STRUCTURED';
      fields: StructuredFields;
      readback_done_at?: number | null;
      confirmed_at?: number | null;
      expected_version?: number | null;
    });

export type OfflineStoreErrorCode =
  | 'unavailable'
  | 'quota_exceeded'
  | 'not_found'
  | 'invalid_draft'
  | 'not_editable'
  | 'failed';

export class OfflineStoreError extends Error {
  readonly code: OfflineStoreErrorCode;

  constructor(code: OfflineStoreErrorCode, message: string) {
    super(message);
    this.name = 'OfflineStoreError';
    this.code = code;
  }
}

/* -------------------------------------------------------------------------- */
/* Privacy                                                                    */
/* -------------------------------------------------------------------------- */

const TEXT_FIELDS = [
  'event_type',
  'site_id',
  'from_site_id',
  'to_site_id',
  'task_id',
  'spec_id',
  'case_id',
  'purchase_order_id',
  'receipt_id',
  'vendor_id',
  'vendor_label',
  'material_id',
  'material_label',
  'unit_code',
  'pack_unit',
  'note',
] as const satisfies ReadonlyArray<keyof StructuredFields>;

const NUMBER_FIELDS = [
  'quantity',
  'pack_quantity',
  'headcount',
  'hours',
  'progress_percent',
] as const satisfies ReadonlyArray<keyof StructuredFields>;

const AMOUNT = String.raw`[\d०-९][\d०-९,]*(?:\.[\d०-९]+)?`;
const CURRENCY_BEFORE = new RegExp(
  String.raw`(?:₹|(?<![\p{L}\p{M}])(?:rs\.?|inr|rupees?|रु\.?|रुपये|रुपए))\s*${AMOUNT}(?:\s*/-)?`,
  'giu',
);
const CURRENCY_AFTER = new RegExp(
  String.raw`${AMOUNT}\s*(?:/-|(?:rs|inr|rupees?|रुपये|रुपयांचे|रुपयांना|रुपए|रुपयों|रुपया|रु)(?![\p{L}\p{M}])\.?)`,
  'giu',
);

/** Replaces currency amounts with an ellipsis; plain quantities are untouched. */
export function redactMoney(text: string): string {
  return text.replace(CURRENCY_BEFORE, '…').replace(CURRENCY_AFTER, '…');
}

/** Copies known, non-financial fields only. Anything else is left behind. */
export function sanitizeFields(input: StructuredFields): StructuredFields {
  const output: StructuredFields = { event_type: '' };
  for (const key of TEXT_FIELDS) {
    const value: unknown = input[key];
    if (typeof value === 'string') output[key] = redactMoney(value);
  }
  for (const key of NUMBER_FIELDS) {
    const value: unknown = input[key];
    if (typeof value === 'number' && Number.isFinite(value)) output[key] = value;
  }
  if (Array.isArray(input.worker_ids)) {
    output.worker_ids = input.worker_ids.filter((id) => typeof id === 'string');
  }
  if (!output.event_type) {
    throw new OfflineStoreError('invalid_draft', 'A structured draft needs an event_type.');
  }
  return output;
}

/* -------------------------------------------------------------------------- */
/* Identifiers and hashing                                                    */
/* -------------------------------------------------------------------------- */

export function newId(): string {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = ((bytes[6] ?? 0) & 0x0f) | 0x40;
  bytes[8] = ((bytes[8] ?? 0) & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
  return [
    hex.slice(0, 8),
    hex.slice(8, 12),
    hex.slice(12, 16),
    hex.slice(16, 20),
    hex.slice(20),
  ].join('-');
}

export async function sha256Hex(bytes: ArrayBuffer): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('');
}

/* -------------------------------------------------------------------------- */
/* Connection                                                                 */
/* -------------------------------------------------------------------------- */

type StoreName = 'drafts' | 'blobs' | 'meta';

/** ArrayBuffer rather than Blob: WebKit has lost Blobs stored in IndexedDB. */
interface StoredBytes {
  id: string;
  draft_id: string;
  bytes: ArrayBuffer;
}

let connection: Promise<IDBDatabase> | null = null;

function openDb(): Promise<IDBDatabase> {
  if (typeof indexedDB === 'undefined') {
    return Promise.reject(
      new OfflineStoreError('unavailable', 'This browser cannot store drafts on the phone.'),
    );
  }
  if (connection) return connection;
  const opening = new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, DB_VERSION);
    request.onupgradeneeded = () => {
      const db = request.result;
      db.createObjectStore('drafts', { keyPath: 'id' }).createIndex('by_owner', 'owner_id');
      db.createObjectStore('blobs', { keyPath: 'id' }).createIndex('by_draft', 'draft_id');
      db.createObjectStore('meta');
    };
    request.onerror = () => reject(toStoreError(request.error));
    request.onsuccess = () => {
      const db = request.result;
      db.onversionchange = () => {
        db.close();
        connection = null;
      };
      db.onclose = () => {
        connection = null;
      };
      resolve(db);
    };
  });
  connection = opening;
  opening.catch(() => {
    if (connection === opening) connection = null;
  });
  return opening;
}

function toStoreError(error: unknown): OfflineStoreError {
  if (error instanceof OfflineStoreError) return error;
  const name = error instanceof Error || error instanceof DOMException ? error.name : '';
  if (name === 'QuotaExceededError') {
    return new OfflineStoreError('quota_exceeded', 'The phone has no space left for drafts.');
  }
  if (name === 'SecurityError' || name === 'InvalidStateError') {
    return new OfflineStoreError('unavailable', 'Phone storage is not available.');
  }
  return new OfflineStoreError('failed', 'The draft could not be stored.');
}

function settle<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function beginTransaction(
  names: StoreName[],
  mode: IDBTransactionMode,
): Promise<IDBTransaction> {
  // "Saved on phone" must survive a flat battery, not just a closed tab.
  const options: IDBTransactionOptions = mode === 'readwrite' ? { durability: 'strict' } : {};
  try {
    return (await openDb()).transaction(names, mode, options);
  } catch (error) {
    if (error instanceof OfflineStoreError) throw error;
    // iOS drops connections while the app is in the background; reopen once.
    connection = null;
    return (await openDb()).transaction(names, mode, options);
  }
}

/** Resolves only after the transaction has completed, not merely been queued. */
async function withTransaction<T>(
  names: StoreName[],
  mode: IDBTransactionMode,
  run: (tx: IDBTransaction) => Promise<T>,
): Promise<T> {
  try {
    const tx = await beginTransaction(names, mode);
    const completed = new Promise<void>((resolve, reject) => {
      tx.oncomplete = () => resolve();
      tx.onabort = () => reject(tx.error ?? new Error('Transaction aborted'));
    });
    completed.catch(() => undefined);
    try {
      const value = await run(tx);
      await completed;
      return value;
    } catch (error) {
      try {
        tx.abort();
      } catch {
        // Already finished or aborted.
      }
      throw error;
    }
  } catch (error) {
    throw toStoreError(error);
  }
}

/* -------------------------------------------------------------------------- */
/* Change notifications                                                       */
/* -------------------------------------------------------------------------- */

const listeners = new Set<() => void>();
let channel: BroadcastChannel | null = null;

function notifyLocal(): void {
  listeners.forEach((listener) => listener());
}

function notifyChanged(): void {
  notifyLocal();
  channel?.postMessage('changed');
}

/** Fires after any draft changes, in this tab or another one. */
export function subscribeDrafts(listener: () => void): () => void {
  listeners.add(listener);
  if (!channel && typeof BroadcastChannel !== 'undefined') {
    channel = new BroadcastChannel(CHANNEL_NAME);
    channel.onmessage = notifyLocal;
  }
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0) {
      channel?.close();
      channel = null;
    }
  };
}

/* -------------------------------------------------------------------------- */
/* Drafts                                                                     */
/* -------------------------------------------------------------------------- */

/** Once this resolves, "Saved on phone" is true. */
export async function createDraft(input: NewDraft): Promise<Draft> {
  if (!input.owner_id) {
    throw new OfflineStoreError('invalid_draft', 'A draft needs an owner_id.');
  }
  const inputs = input.attachments ?? [];
  if (input.kind === 'RAW' && inputs.length === 0) {
    throw new OfflineStoreError('invalid_draft', 'A RAW draft needs a photo or a recording.');
  }

  const now = Date.now();
  const id = newId();
  // Hash first: a transaction would close itself while waiting for the digest.
  const files: StoredBytes[] = [];
  const attachments: DraftAttachment[] = [];
  for (const item of inputs) {
    const bytes = await item.blob.arrayBuffer();
    const attachmentId = newId();
    files.push({ id: attachmentId, draft_id: id, bytes });
    attachments.push({
      id: attachmentId,
      role: item.role,
      content_type: item.blob.type || 'application/octet-stream',
      size_bytes: bytes.byteLength,
      sha256: await sha256Hex(bytes),
      captured_at: item.captured_at ?? now,
      duration_ms: item.duration_ms ?? null,
      object_key: null,
    });
  }

  const base: DraftBase = {
    id,
    owner_id: input.owner_id,
    idempotency_key: newId(),
    status: 'SAVED_ON_PHONE',
    locale: input.locale,
    site_id: input.site_id ?? null,
    created_at: now,
    updated_at: now,
    expires_at: now + DRAFT_TTL_MS,
    attempt_count: 0,
    next_attempt_at: 0,
    problem: null,
    server_ref: null,
    committed_at: null,
    attachments,
  };
  const draft: Draft =
    input.kind === 'RAW'
      ? { ...base, kind: 'RAW' }
      : {
          ...base,
          kind: 'STRUCTURED',
          fields: sanitizeFields(input.fields),
          readback_done_at: input.readback_done_at ?? null,
          confirmed_at: input.confirmed_at ?? null,
          expected_version: input.expected_version ?? null,
        };

  await withTransaction(['drafts', 'blobs'], 'readwrite', async (tx) => {
    for (const file of files) tx.objectStore('blobs').add(file);
    await settle(tx.objectStore('drafts').add(draft));
  });
  notifyChanged();
  return draft;
}

export async function getDraft(id: string): Promise<Draft | null> {
  const draft = await withTransaction(['drafts'], 'readonly', (tx) =>
    settle<Draft | undefined>(tx.objectStore('drafts').get(id)),
  );
  return draft && draft.expires_at > Date.now() ? draft : null;
}

/** One user's live drafts, oldest first. */
export async function listDrafts(ownerId: string): Promise<Draft[]> {
  const drafts = await withTransaction(['drafts'], 'readonly', (tx) =>
    settle<Draft[]>(tx.objectStore('drafts').index('by_owner').getAll(ownerId)),
  );
  const now = Date.now();
  return drafts
    .filter((draft) => draft.expires_at > now)
    .sort((a, b) => a.created_at - b.created_at);
}

/**
 * Atomic read-modify-write. `change` must be synchronous. Resolves to `null`
 * if the draft has gone, for example because the user deleted it mid-sync.
 */
export async function updateDraft(
  id: string,
  change: (draft: Draft) => Draft,
): Promise<Draft | null> {
  const updated = await withTransaction(['drafts'], 'readwrite', async (tx) => {
    const store = tx.objectStore('drafts');
    const existing = await settle<Draft | undefined>(store.get(id));
    if (!existing) return null;
    const next = change(existing);
    if (next.kind === 'STRUCTURED') next.fields = sanitizeFields(next.fields);
    next.updated_at = Date.now();
    await settle(store.put(next));
    return next;
  });
  if (updated) notifyChanged();
  return updated;
}

/**
 * Hands a draft to the sync engine. A structured draft must have been read back
 * and then confirmed, in that order.
 */
export async function queueDraft(id: string): Promise<Draft> {
  const queued = await updateDraft(id, (draft) => {
    if (draft.status === 'RECORDED_CENTRALLY' || draft.status === 'WAITING_TO_SYNC') return draft;
    if (
      draft.kind === 'STRUCTURED' &&
      (draft.readback_done_at === null ||
        draft.confirmed_at === null ||
        draft.confirmed_at < draft.readback_done_at)
    ) {
      throw new OfflineStoreError('invalid_draft', 'Read the draft back and confirm it first.');
    }
    return {
      ...draft,
      status: 'WAITING_TO_SYNC',
      problem: null,
      attempt_count: 0,
      next_attempt_at: 0,
    };
  });
  if (!queued) throw new OfflineStoreError('not_found', 'The draft no longer exists.');
  return queued;
}

/**
 * Corrects a structured draft and clears its confirmation, so it has to be read
 * back again. It gets a new idempotency key because the content has changed.
 * Drafts already handed to sync are refused: the server may have them.
 */
export async function reviseDraft(
  id: string,
  fields: StructuredFields,
  expectedVersion: number | null = null,
): Promise<StructuredDraft> {
  const revised = await updateDraft(id, (draft) => {
    if (draft.kind !== 'STRUCTURED') {
      throw new OfflineStoreError('not_editable', 'Only structured drafts can be edited.');
    }
    if (draft.status !== 'SAVED_ON_PHONE' && draft.status !== 'NEEDS_ATTENTION') {
      throw new OfflineStoreError('not_editable', 'This draft is already being sent.');
    }
    return {
      ...draft,
      fields,
      expected_version: expectedVersion,
      idempotency_key: newId(),
      status: 'SAVED_ON_PHONE',
      readback_done_at: null,
      confirmed_at: null,
      problem: null,
      attempt_count: 0,
      next_attempt_at: 0,
    };
  });
  if (!revised || revised.kind !== 'STRUCTURED') {
    throw new OfflineStoreError('not_found', 'The draft no longer exists.');
  }
  return revised;
}

/** Records the read-back finishing, then the user's Yes. */
export async function confirmDraft(
  id: string,
  times: { readback_done_at: number; confirmed_at: number },
): Promise<Draft> {
  const confirmed = await updateDraft(id, (draft) => {
    if (draft.kind !== 'STRUCTURED' || draft.status !== 'SAVED_ON_PHONE') {
      throw new OfflineStoreError('not_editable', 'This draft is not waiting for a confirmation.');
    }
    return { ...draft, ...times };
  });
  if (!confirmed) throw new OfflineStoreError('not_found', 'The draft no longer exists.');
  return confirmed;
}

export async function readAttachment(attachment: DraftAttachment): Promise<Blob | null> {
  const stored = await withTransaction(['blobs'], 'readonly', (tx) =>
    settle<StoredBytes | undefined>(tx.objectStore('blobs').get(attachment.id)),
  );
  return stored ? new Blob([stored.bytes], { type: attachment.content_type }) : null;
}

async function deleteBytes(tx: IDBTransaction, draftId: string): Promise<void> {
  const blobs = tx.objectStore('blobs');
  const keys = await settle(blobs.index('by_draft').getAllKeys(draftId));
  for (const key of keys) blobs.delete(key);
}

/** Marks the draft as recorded and frees its photo and audio in one step. */
export async function markCommitted(id: string, serverRef: string | null): Promise<Draft | null> {
  const committed = await withTransaction(['drafts', 'blobs'], 'readwrite', async (tx) => {
    const store = tx.objectStore('drafts');
    const draft = await settle<Draft | undefined>(store.get(id));
    if (!draft) return null;
    const now = Date.now();
    const next: Draft = {
      ...draft,
      status: 'RECORDED_CENTRALLY',
      server_ref: serverRef ?? draft.server_ref,
      committed_at: now,
      updated_at: now,
      problem: null,
    };
    await settle(store.put(next));
    await deleteBytes(tx, id);
    return next;
  });
  if (committed) notifyChanged();
  return committed;
}

export async function deleteDraft(id: string): Promise<void> {
  await withTransaction(['drafts', 'blobs'], 'readwrite', async (tx) => {
    await settle(tx.objectStore('drafts').delete(id));
    await deleteBytes(tx, id);
  });
  notifyChanged();
}

const expiredKey = (ownerId: string): string => `expired-unsent:${ownerId}`;

/**
 * Erases every draft past its seven days, for all users of the phone. Drafts
 * that were never sent are counted so their owner can be told.
 */
export async function purgeExpired(now = Date.now()): Promise<number> {
  const removed = await withTransaction(['drafts', 'blobs', 'meta'], 'readwrite', async (tx) => {
    const drafts = await settle<Draft[]>(tx.objectStore('drafts').getAll());
    const expired = drafts.filter((draft) => draft.expires_at <= now);
    const unsent = new Map<string, number>();
    for (const draft of expired) {
      await settle(tx.objectStore('drafts').delete(draft.id));
      await deleteBytes(tx, draft.id);
      if (draft.status !== 'RECORDED_CENTRALLY') {
        unsent.set(draft.owner_id, (unsent.get(draft.owner_id) ?? 0) + 1);
      }
    }
    const meta = tx.objectStore('meta');
    for (const [ownerId, count] of unsent) {
      const previous = await settle<unknown>(meta.get(expiredKey(ownerId)));
      const total = (typeof previous === 'number' ? previous : 0) + count;
      await settle(meta.put(total, expiredKey(ownerId)));
    }
    return expired.length;
  });
  if (removed > 0) notifyChanged();
  return removed;
}

/** How many of this user's drafts expired before they could be sent. */
export async function countExpiredUnsent(ownerId: string): Promise<number> {
  const value = await withTransaction(['meta'], 'readonly', (tx) =>
    settle<unknown>(tx.objectStore('meta').get(expiredKey(ownerId))),
  );
  return typeof value === 'number' ? value : 0;
}

export async function acknowledgeExpired(ownerId: string): Promise<void> {
  await withTransaction(['meta'], 'readwrite', (tx) =>
    settle(tx.objectStore('meta').delete(expiredKey(ownerId))),
  );
  notifyChanged();
}

/* -------------------------------------------------------------------------- */
/* Lease: the lock used where the Web Locks API is missing                    */
/* -------------------------------------------------------------------------- */

interface Lease {
  holder: string;
  expires_at: number;
}

const LEASE_KEY = 'sync-lease';

/** Takes or renews the lease. Resolves to `false` if another tab holds it. */
export function acquireLease(holder: string, ttlMs: number): Promise<boolean> {
  return withTransaction(['meta'], 'readwrite', async (tx) => {
    const meta = tx.objectStore('meta');
    const lease = await settle<Lease | undefined>(meta.get(LEASE_KEY));
    const now = Date.now();
    if (lease && lease.holder !== holder && lease.expires_at > now) return false;
    const next: Lease = { holder, expires_at: now + ttlMs };
    await settle(meta.put(next, LEASE_KEY));
    return true;
  });
}

export function releaseLease(holder: string): Promise<void> {
  return withTransaction(['meta'], 'readwrite', async (tx) => {
    const meta = tx.objectStore('meta');
    const lease = await settle<Lease | undefined>(meta.get(LEASE_KEY));
    if (lease?.holder === holder) await settle(meta.delete(LEASE_KEY));
  });
}

/* -------------------------------------------------------------------------- */
/* Field context: who is signed in and what the keypad offers, for offline use */
/* -------------------------------------------------------------------------- */

export interface StoredFieldContext {
  user_id: string;
  site: { id: string; name: string } | null;
  materials: Array<{
    id: string;
    icon: string;
    label: Record<DraftLocale, string>;
    unit_code: string;
    unit_label: Record<DraftLocale, string>;
    pack_quantity: number | null;
    pack_unit: string | null;
  }>;
  vendors: Array<{ id: string; name: string }>;
}

interface StoredContextRecord {
  saved_at: number;
  context: StoredFieldContext;
}

const CONTEXT_KEY = 'field-context';

function pickLabels(labels: Record<DraftLocale, string>): Record<DraftLocale, string> {
  return { mr: redactMoney(labels.mr), hi: redactMoney(labels.hi), en: redactMoney(labels.en) };
}

/** Field by field, so a rate the server adds later cannot be stored by accident. */
export async function saveFieldContext(context: StoredFieldContext): Promise<void> {
  const record: StoredContextRecord = {
    saved_at: Date.now(),
    context: {
      user_id: context.user_id,
      site: context.site ? { id: context.site.id, name: context.site.name } : null,
      materials: context.materials.map((item) => ({
        id: item.id,
        icon: item.icon,
        label: pickLabels(item.label),
        unit_code: item.unit_code,
        unit_label: pickLabels(item.unit_label),
        pack_quantity: item.pack_quantity,
        pack_unit: item.pack_unit,
      })),
      vendors: context.vendors.map((item) => ({ id: item.id, name: item.name })),
    },
  };
  await withTransaction(['meta'], 'readwrite', (tx) =>
    settle(tx.objectStore('meta').put(record, CONTEXT_KEY)),
  );
}

export async function readFieldContext(): Promise<StoredFieldContext | null> {
  const record = await withTransaction(['meta'], 'readonly', (tx) =>
    settle<StoredContextRecord | undefined>(tx.objectStore('meta').get(CONTEXT_KEY)),
  );
  if (!record || Date.now() - record.saved_at > DRAFT_TTL_MS) return null;
  return record.context;
}

/** Called on sign-out so the next person on a shared phone starts clean. */
export async function clearFieldContext(): Promise<void> {
  await withTransaction(['meta'], 'readwrite', (tx) =>
    settle(tx.objectStore('meta').delete(CONTEXT_KEY)),
  );
}
