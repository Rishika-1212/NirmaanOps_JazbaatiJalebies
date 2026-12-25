'use client';

import { keepPreviousData, useMutation, useQuery, useQueryClient, type UseQueryResult } from '@tanstack/react-query';
import { useCallback, useRef } from 'react';
import { newId } from '@/lib/offline/db';
import { normalizeRole } from '@/lib/rbac';
import { ApiError, apiRequest, setClientRole, type RequestOptions } from './client';
import { canSeeMoney } from './presentable';
import { POLL_INTERVAL_MS, useIsLive } from './realtime';
import type { Me, Preferences } from './types';

export function useMe(): UseQueryResult<Me, Error> {
  return useQuery<Me, Error>({
    queryKey: ['me'],
    queryFn: async ({ signal }) => {
      const raw = await apiRequest<Me & { full_name?: string }>('/me', { signal });
      const me: Me = {
        ...raw,
        name: (raw.name || raw.full_name || '').trim(),
        role: normalizeRole(raw.role),
        avatar_url: raw.avatar_url ?? null,
      };
      // Set before any other query runs: they all wait for this one.
      setClientRole(me.role);
      return me;
    },
    staleTime: 5 * 60_000,
  });
}

export function useCanSeeMoney(): boolean {
  return canSeeMoney(useMe().data?.role);
}

export interface ApiQueryOptions {
  enabled?: boolean;
  /** Overrides the 30-second fallback, for example while a job is running. */
  pollMs?: number | false;
  staleTime?: number;
}

/**
 * Reads `/api/v1{path}`. `topic` is the first part of the query key and the
 * name the socket uses to invalidate it.
 */
export function useApi<T>(topic: string, path: string | null, options: ApiQueryOptions = {}): UseQueryResult<T, Error> {
  const me = useMe();
  const live = useIsLive();
  return useQuery<T, Error>({
    // The role is part of the key: one person's figures never serve another.
    queryKey: [topic, path, me.data?.id, me.data?.role],
    queryFn: ({ signal }) => apiRequest<T>(path ?? '', { signal }),
    enabled: me.data !== undefined && path !== null && options.enabled !== false,
    refetchInterval: options.pollMs ?? (live ? false : POLL_INTERVAL_MS),
    placeholderData: keepPreviousData,
    ...(options.staleTime === undefined ? {} : { staleTime: options.staleTime }),
  });
}

export interface ActionRequest {
  path: string;
  method?: RequestOptions['method'];
  body?: unknown;
  timeoutMs?: number;
}

/**
 * A write. The idempotency key is kept while the same request is retried after
 * a lost connection, so pressing the button again cannot record it twice.
 * A 409 also refreshes `topics`, because the screen is showing an old version.
 */
export function useAction<TResult = unknown>(topics: readonly string[]) {
  const client = useQueryClient();
  const pending = useRef<{ request: string; key: string } | null>(null);
  const invalidate = useCallback(
    () => Promise.all(topics.map((topic) => client.invalidateQueries({ queryKey: [topic] }))),
    [client, topics],
  );
  return useMutation<TResult, Error, ActionRequest>({
    mutationFn: async ({ path, method = 'POST', body, timeoutMs }) => {
      const request = body instanceof FormData ? newId() : `${method} ${path} ${JSON.stringify(body)}`;
      if (pending.current?.request !== request) pending.current = { request, key: newId() };
      const { key } = pending.current;
      try {
        const result = await apiRequest<TResult>(path, {
          method, body, idempotencyKey: key, ...(timeoutMs ? { timeoutMs } : {}),
        });
        pending.current = null;
        return result;
      } catch (error) {
        const uncertain = error instanceof ApiError && (error.status === 0 || error.status >= 500);
        if (!uncertain) pending.current = null;
        throw error;
      }
    },
    onSuccess: () => void invalidate(),
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409) void invalidate();
    },
  });
}

export const DEFAULT_PREFERENCES: Preferences = {
  theme: 'light', accent: 'coral', locale: 'en', auto_speak: true, hands_free: false, vad_threshold: 0.3, voice_speed: 1,
};

export function usePreferences() {
  const client = useQueryClient();
  const me = useMe();
  const key = ['preferences'];
  const query = useQuery<Preferences, Error>({
    queryKey: key,
    queryFn: ({ signal }) => apiRequest<Preferences>('/preferences', { signal }),
    enabled: me.data !== undefined,
    staleTime: 60_000,
  });
  const update = useMutation<Preferences, Error, Partial<Preferences>, { previous: Preferences | undefined }>({
    mutationFn: (change) => apiRequest<Preferences>('/preferences', { method: 'PATCH', body: change, idempotencyKey: newId() }),
    onMutate: async (change) => {
      await client.cancelQueries({ queryKey: key });
      const previous = client.getQueryData<Preferences>(key);
      client.setQueryData<Preferences>(key, { ...DEFAULT_PREFERENCES, ...previous, ...change });
      return { previous };
    },
    onError: (_error, _change, context) => {
      if (context) client.setQueryData(key, context.previous);
    },
    onSettled: () => void client.invalidateQueries({ queryKey: key }),
  });
  return { preferences: query.data ?? DEFAULT_PREFERENCES, loaded: query.data !== undefined, update };
}
