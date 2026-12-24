'use client';

import { useQueryClient, type QueryClient } from '@tanstack/react-query';
import { useEffect, useSyncExternalStore } from 'react';
import { getAccessToken } from './client';

/**
 * Live updates. The socket carries no sensitive payloads, only event types and
 * topic names to invalidate. While it is down every query polls every 30 seconds.
 */
export const POLL_INTERVAL_MS = 30_000;
const PING_INTERVAL_MS = 25_000;

let connected = false;
const listeners = new Set<() => void>();

function setConnected(next: boolean): void {
  if (connected === next) return;
  connected = next;
  listeners.forEach((listener) => listener());
}

function socketUrl(): string {
  const configured = process.env.NEXT_PUBLIC_WS_URL;
  if (configured) return configured;
  const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws';
  return `${scheme}://${window.location.host}/api/v1/ws`;
}

const RESOURCE_TOPICS: Record<string, readonly string[]> = {
  site: ['sites', 'overview'],
  worker: ['workforce', 'overview'],
  attendance: ['workforce', 'overview'],
  org: ['overview', 'assumptions'],
  org_assumptions: ['overview', 'assumptions'],
  user: ['users'],
  user_preferences: ['preferences'],
  bill: ['cash', 'obligations', 'overview'],
  payment_obligation: ['cash', 'obligations', 'overview'],
  funding_tranche: ['cash', 'overview'],
  stock_balance: ['stock', 'overview'],
  stock_ledger: ['ledger', 'stock', 'invariants'],
  transfer: ['stock', 'invariants'],
  pending_action: ['notices', 'overview'],
  risk_case: ['notices', 'cases', 'overview'],
  risk_signal: ['notices', 'cases', 'overview'],
  spec: ['specs'],
};

function handleMessage(
  data: unknown,
  client: QueryClient,
  onReady: () => void,
): void {
  if (typeof data !== 'string') return;
  let message: unknown;
  try {
    message = JSON.parse(data);
  } catch {
    return;
  }
  if (!message || typeof message !== 'object') return;
  const { type, topics, resource_type } = message as {
    type?: unknown;
    topics?: unknown;
    resource_type?: unknown;
  };
  if (type === 'ready') {
    onReady();
    return;
  }
  if (type === 'ping') return;
  if (type === 'invalidate') {
    if (!Array.isArray(topics)) {
      void client.invalidateQueries();
      return;
    }
    for (const topic of topics) void client.invalidateQueries({ queryKey: [topic] });
    return;
  }
  if (type === 'event') {
    const mapped = typeof resource_type === 'string' ? RESOURCE_TOPICS[resource_type] : undefined;
    const targets = mapped ?? ['overview', 'notices'];
    for (const topic of targets) void client.invalidateQueries({ queryKey: [topic] });
  }
}

/** Mount once per app area. */
export function useRealtime(enabled: boolean): void {
  const client = useQueryClient();
  useEffect(() => {
    if (!enabled) return;
    let socket: WebSocket | null = null;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let ping: ReturnType<typeof setInterval> | undefined;
    let attempt = 0;
    let disposed = false;
    let openedBefore = false;

    const connect = (): void => {
      if (disposed) return;
      try {
        socket = new WebSocket(socketUrl());
      } catch {
        schedule();
        return;
      }
      socket.onopen = () => {
        attempt = 0;
        void (async () => {
          const token = await getAccessToken().catch(() => null);
          if (disposed || !socket || socket.readyState !== WebSocket.OPEN) return;
          if (!token) {
            socket.close();
            return;
          }
          socket.send(JSON.stringify({ type: 'auth', access_token: token }));
        })();
      };
      socket.onmessage = (event) =>
        handleMessage(event.data, client, () => {
          setConnected(true);
          if (openedBefore) void client.invalidateQueries();
          openedBefore = true;
          clearInterval(ping);
          ping = setInterval(() => {
            if (socket?.readyState === WebSocket.OPEN) socket.send('{"type":"ping"}');
          }, PING_INTERVAL_MS);
        });
      socket.onclose = (event) => {
        clearInterval(ping);
        setConnected(false);
        if (event.code !== 4403) schedule();
      };
    };
    const schedule = (): void => {
      if (disposed) return;
      clearTimeout(retry);
      const ceiling = Math.min(60_000, 1_000 * 2 ** attempt);
      attempt += 1;
      retry = setTimeout(connect, 500 + Math.random() * ceiling);
    };

    connect();
    return () => {
      disposed = true;
      clearTimeout(retry);
      clearInterval(ping);
      if (socket) {
        socket.onclose = null;
        socket.close();
      }
      setConnected(false);
    };
  }, [client, enabled]);
}

export function useIsLive(): boolean {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    () => connected,
    () => false,
  );
}
