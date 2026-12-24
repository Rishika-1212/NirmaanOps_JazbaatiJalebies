/**
 * Sends queued drafts when there is a network.
 *
 * One pass, held under a lock so two tabs never send the same draft:
 *   refresh the session -> upload photos, then audio -> submit the draft.
 *
 * A draft the server refuses (409, 422 and similar) is set aside for its owner
 * and the rest carry on. A lost connection or a server fault is retried with
 * jittered backoff from 2 to 300 seconds. Nothing is called recorded until the
 * server answers COMMITTED.
 */

import { ApiError, apiRequest, refreshSession } from '@/lib/api/client';
import type { DraftSubmission, ServerDraft, UploadTicket } from '@/lib/api/types';
import {
  acquireLease,
  clearFieldContext,
  listDrafts,
  markCommitted,
  newId,
  purgeExpired,
  readAttachment,
  releaseLease,
  subscribeDrafts,
  updateDraft,
  type Draft,
  type DraftAttachment,
} from './db';

const LOCK_NAME = 'nirmaanops-sync';
const LEASE_TTL_MS = 30_000;
const LEASE_RENEW_MS = 10_000;
const BACKOFF_MIN_MS = 2_000;
const BACKOFF_MAX_MS = 300_000;
const UPLOAD_TIMEOUT_MS = 120_000;
/** How often to ask about a draft the server has accepted but not finished reading. */
const PROCESSING_POLL_MS = 3_000;

/** Problem codes this engine sets itself; the rest come from the server. */
export const AWAITING_CONFIRMATION = 'awaiting_confirmation';
export const NOT_UNDERSTOOD = 'not_understood';
export const FILE_MISSING = 'file_missing';

export type SyncOutcome = 'done' | 'busy' | 'offline' | 'signed_out' | 'retry_later';

/** Random within the upper half of the window, so a site's phones spread out. */
export function backoffMs(attempt: number, random: () => number = Math.random): number {
  const ceiling = Math.min(BACKOFF_MAX_MS, BACKOFF_MIN_MS * 2 ** Math.max(0, attempt));
  return Math.round(Math.max(BACKOFF_MIN_MS, ceiling / 2 + random() * (ceiling / 2)));
}

/* -------------------------------------------------------------------------- */
/* Lock                                                                       */
/* -------------------------------------------------------------------------- */

/** Resolves to `null` without running `work` if another tab is syncing. */
async function withSyncLock<T>(work: (signal: AbortSignal) => Promise<T>): Promise<T | null> {
  const controller = new AbortController();
  if (navigator.locks) {
    return navigator.locks.request(LOCK_NAME, { ifAvailable: true }, async (lock) =>
      lock ? work(controller.signal) : null,
    );
  }
  const holder = newId();
  if (!(await acquireLease(holder, LEASE_TTL_MS))) return null;
  const renew = setInterval(() => {
    acquireLease(holder, LEASE_TTL_MS)
      .then((held) => {
        if (!held) controller.abort();
      })
      .catch(() => controller.abort());
  }, LEASE_RENEW_MS);
  try {
    return await work(controller.signal);
  } finally {
    clearInterval(renew);
    await releaseLease(holder).catch(() => undefined);
  }
}

/* -------------------------------------------------------------------------- */
/* Sending one draft                                                          */
/* -------------------------------------------------------------------------- */

class MissingFileError extends Error {}

async function putObject(ticket: UploadTicket, blob: Blob, signal: AbortSignal): Promise<void> {
  const controller = new AbortController();
  const abort = (): void => controller.abort();
  const timer = setTimeout(abort, UPLOAD_TIMEOUT_MS);
  signal.addEventListener('abort', abort, { once: true });
  let response: Response;
  try {
    // Straight to the object store: no cookies, only the headers that were signed.
    response = await fetch(ticket.upload_url, {
      method: 'PUT',
      headers: ticket.headers,
      body: blob,
      credentials: 'omit',
      signal: controller.signal,
    });
  } catch {
    throw new ApiError(0, 'network', 'The upload was interrupted.');
  } finally {
    clearTimeout(timer);
    signal.removeEventListener('abort', abort);
  }
  // 403 is usually an expired signature. The next attempt asks for a new one.
  if (!response.ok) throw new ApiError(503, 'upload_failed', 'The upload was not accepted.');
}

async function uploadAttachment(
  draftId: string,
  attachment: DraftAttachment,
  signal: AbortSignal,
): Promise<string> {
  if (attachment.object_key) return attachment.object_key;
  const blob = await readAttachment(attachment);
  if (!blob) throw new MissingFileError();
  const ticket = await apiRequest<UploadTicket>('/uploads/presign', {
    method: 'POST',
    body: {
      role: attachment.role,
      content_type: attachment.content_type,
      size_bytes: attachment.size_bytes,
      sha256: attachment.sha256,
    },
    signal,
  });
  if (!ticket.exists) await putObject(ticket, blob, signal);
  // Remembered at once, so a retry does not upload the same photo again.
  await updateDraft(draftId, (draft) => ({
    ...draft,
    attachments: draft.attachments.map((item) =>
      item.id === attachment.id ? { ...item, object_key: ticket.object_key } : item,
    ),
  }));
  return ticket.object_key;
}

async function submit(draft: Draft, signal: AbortSignal): Promise<ServerDraft> {
  const ordered = [...draft.attachments].sort(
    (a, b) => Number(b.role === 'photo') - Number(a.role === 'photo'),
  );
  const attachments: DraftSubmission['attachments'] = [];
  for (const item of ordered) {
    attachments.push({
      role: item.role,
      object_key: await uploadAttachment(draft.id, item, signal),
      sha256: item.sha256,
      content_type: item.content_type,
    });
  }
  const body: DraftSubmission = {
    kind: draft.kind,
    client_draft_id: draft.id,
    locale: draft.locale,
    site_id: draft.site_id,
    captured_at: new Date(draft.created_at).toISOString(),
    attachments,
  };
  if (draft.kind === 'STRUCTURED') {
    body.fields = draft.fields;
    if (draft.readback_done_at) body.readback_done_at = new Date(draft.readback_done_at).toISOString();
    if (draft.confirmed_at) body.confirmed_at = new Date(draft.confirmed_at).toISOString();
    body.expected_version = draft.expected_version;
  }
  return apiRequest<ServerDraft>('/field/drafts', {
    method: 'POST',
    body,
    idempotencyKey: draft.idempotency_key,
    signal,
  });
}

function setAside(id: string, code: string, httpStatus: number | null, serverRef?: string) {
  return updateDraft(id, (draft) => ({
    ...draft,
    status: 'NEEDS_ATTENTION',
    server_ref: serverRef ?? draft.server_ref,
    problem: { code, http_status: httpStatus, at: Date.now() },
  }));
}

/** Files the server's answer. Only COMMITTED counts as recorded. */
export async function applyServerDraft(draftId: string, server: ServerDraft): Promise<void> {
  switch (server.state) {
    case 'COMMITTED':
      await markCommitted(draftId, server.id);
      return;
    case 'AWAITING_CONFIRMATION':
      await setAside(draftId, AWAITING_CONFIRMATION, null, server.id);
      return;
    case 'NOT_UNDERSTOOD':
      await setAside(draftId, NOT_UNDERSTOOD, null, server.id);
      return;
    case 'REJECTED':
      await setAside(draftId, 'rejected', null, server.id);
      return;
    default:
      await updateDraft(draftId, (draft) => ({
        ...draft,
        server_ref: server.id,
        attempt_count: 0,
        next_attempt_at: Date.now() + PROCESSING_POLL_MS,
      }));
  }
}

type Verdict = 'continue' | 'stop_offline' | 'stop_signed_out';

async function sendDraft(draft: Draft, signal: AbortSignal): Promise<Verdict> {
  try {
    const server = draft.server_ref
      ? await apiRequest<ServerDraft>(`/field/drafts/${encodeURIComponent(draft.server_ref)}`, { signal })
      : await submit(draft, signal);
    await applyServerDraft(draft.id, server);
    return 'continue';
  } catch (error) {
    if (signal.aborted) return 'stop_offline';
    if (error instanceof MissingFileError) {
      await setAside(draft.id, FILE_MISSING, null);
      return 'continue';
    }
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 401 || error.status === 403) {
      if (error.status === 401) return 'stop_signed_out';
      await setAside(draft.id, error.code, error.status);
      return 'continue';
    }
    const temporary =
      error.status === 0 || error.status === 408 || error.status === 425 ||
      error.status === 429 || error.status >= 500;
    if (!temporary) {
      // 409, 422 and other refusals concern this draft alone.
      await setAside(draft.id, error.code, error.status);
      return 'continue';
    }
    await updateDraft(draft.id, (current) => ({
      ...current,
      next_attempt_at: Date.now() + backoffMs(current.attempt_count),
      attempt_count: current.attempt_count + 1,
    }));
    return error.status === 0 ? 'stop_offline' : 'continue';
  }
}

/* -------------------------------------------------------------------------- */
/* One pass                                                                   */
/* -------------------------------------------------------------------------- */

let authFailures = 0;
let authRetryAt = 0;

const isDue = (draft: Draft, now: number): boolean =>
  draft.status === 'WAITING_TO_SYNC' && draft.next_attempt_at <= now;

export async function syncNow(ownerId: string): Promise<SyncOutcome> {
  if (!navigator.onLine) return 'offline';
  const outcome = await withSyncLock<SyncOutcome>(async (signal) => {
    await purgeExpired();
    if (!(await listDrafts(ownerId)).some((draft) => isDue(draft, Date.now()))) return 'done';

    try {
      const session = await refreshSession();
      // Site phones are shared: never send one person's drafts as another.
      if (session.user_id && session.user_id !== ownerId) return 'signed_out';
      authFailures = 0;
      authRetryAt = 0;
    } catch (error) {
      if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
        return 'signed_out';
      }
      authRetryAt = Date.now() + backoffMs(authFailures);
      authFailures += 1;
      return 'retry_later';
    }

    // Read the queue again after each draft: one may have been added or deleted.
    const tried = new Set<string>();
    for (;;) {
      if (signal.aborted) return 'busy';
      const next = (await listDrafts(ownerId)).find(
        (draft) => isDue(draft, Date.now()) && !tried.has(draft.id),
      );
      if (!next) return 'done';
      tried.add(next.id);
      const verdict = await sendDraft(next, signal);
      if (verdict === 'stop_signed_out') return 'signed_out';
      if (verdict === 'stop_offline') return 'retry_later';
    }
  });
  return outcome ?? 'busy';
}

/* -------------------------------------------------------------------------- */
/* Background engine                                                          */
/* -------------------------------------------------------------------------- */

let signedOutOwner: string | null = null;
const signedOutListeners = new Set<() => void>();

function setSignedOut(ownerId: string | null): void {
  if (signedOutOwner === ownerId) return;
  signedOutOwner = ownerId;
  signedOutListeners.forEach((listener) => listener());
}

/** For the "sign in again to send" notice. */
export function subscribeSignedOut(listener: () => void): () => void {
  signedOutListeners.add(listener);
  return () => {
    signedOutListeners.delete(listener);
  };
}
export const isSyncSignedOut = (): boolean => signedOutOwner !== null;

/** Runs until the returned function is called. Mount once per signed-in user. */
export function startSyncEngine(ownerId: string): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let running = false;
  let rerun = false;
  let disposed = false;

  const schedule = async (): Promise<void> => {
    clearTimeout(timer);
    const waiting = (await listDrafts(ownerId).catch(() => [] as Draft[])).filter(
      (draft) => draft.status === 'WAITING_TO_SYNC',
    );
    if (disposed || waiting.length === 0) return;
    const earliest = Math.min(...waiting.map((draft) => draft.next_attempt_at));
    const due = Math.max(earliest, authRetryAt);
    // The floor covers a pass that found the lock taken by another tab.
    const wait = Math.min(BACKOFF_MAX_MS, Math.max(BACKOFF_MIN_MS, due - Date.now()));
    timer = setTimeout(() => void run(), wait);
  };

  const run = async (): Promise<void> => {
    if (disposed) return;
    if (running) {
      rerun = true;
      return;
    }
    running = true;
    try {
      const outcome = await syncNow(ownerId);
      if (outcome === 'signed_out') {
        setSignedOut(ownerId);
        return;
      }
      if (outcome === 'done') setSignedOut(null);
      if (outcome !== 'offline') await schedule();
    } catch {
      // Storage failed; the next trigger tries again.
    } finally {
      running = false;
      if (rerun) {
        rerun = false;
        void run();
      }
    }
  };

  const onOnline = (): void => {
    authRetryAt = 0;
    void run();
  };
  const onVisible = (): void => {
    if (document.visibilityState === 'visible') void run();
  };
  /** A newly queued draft goes out now; a draft in backoff keeps its wait. */
  const onDraftsChanged = (): void => {
    if (running) {
      rerun = true;
      return;
    }
    void listDrafts(ownerId)
      .then((drafts) => {
        if (drafts.some((d) => isDue(d, Date.now())) && Date.now() >= authRetryAt) return run();
        return schedule();
      })
      .catch(() => undefined);
  };

  window.addEventListener('online', onOnline);
  document.addEventListener('visibilitychange', onVisible);
  const unsubscribe = subscribeDrafts(onDraftsChanged);
  void requestPersistentStorage();
  void run();

  return () => {
    disposed = true;
    clearTimeout(timer);
    window.removeEventListener('online', onOnline);
    document.removeEventListener('visibilitychange', onVisible);
    unsubscribe();
  };
}

/** Asks the browser not to evict drafts when the phone runs low on space. */
export async function requestPersistentStorage(): Promise<boolean> {
  try {
    if (!navigator.storage?.persist) return false;
    return (await navigator.storage.persisted()) || (await navigator.storage.persist());
  } catch {
    return false;
  }
}

/* -------------------------------------------------------------------------- */
/* Signing out                                                                */
/* -------------------------------------------------------------------------- */

/** Drafts that exist only on this phone, or that still need their owner. */
export async function countUnsynced(ownerId: string): Promise<number> {
  const drafts = await listDrafts(ownerId).catch(() => [] as Draft[]);
  return drafts.filter((draft) => draft.status !== 'RECORDED_CENTRALLY').length;
}

export type SignOutResult = { signedOut: true } | { signedOut: false; unsynced: number };

/**
 * Refuses while drafts are unsent, unless the person has seen the warning.
 * Drafts stay on the phone for the same user until their seven days are up.
 */
export async function signOut(
  ownerId: string,
  options: { warned: boolean },
): Promise<SignOutResult> {
  const unsynced = await countUnsynced(ownerId);
  if (unsynced > 0 && !options.warned) return { signedOut: false, unsynced };
  await apiRequest<void>('/auth/logout', { method: 'POST' });
  await clearFieldContext().catch(() => undefined);
  return { signedOut: true };
}
