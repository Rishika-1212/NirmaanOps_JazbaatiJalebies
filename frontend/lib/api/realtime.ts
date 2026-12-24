'use client';

import { useQueryClient, type QueryClient } from '@tanstack/react-query';
import { useEffect, useSyncExternalStore } from 'react';

/**
 * Live updates. The socket carries no data, only the names of the topics that
 * changed: `{"type":"invalidate","topics":["cash","stock"]}`. While it is down
 * every query polls every 30 seconds instead.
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

function handleMessage(data: unknown, client: QueryClient): void {
  if (typeof data !== 'string') return;
  let message: unknown;
  try {
    message = JSON.parse(data);
  } catch {
    return;
  }
  if (!message || typeof message !== 'object') return;
  const { type, topics } = message as { type?: unknown; topics?: unknown };
  if (type !== 'invalidate') return;
  if (!Array.isArray(topics)) {
    void client.invalidateQueries();
    return;
  }
  for (const topic of topics) void client.invalidateQueries({ queryKey: [topic] });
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
        setConnected(true);
        // Anything that changed while the socket was down was missed.
        if (openedBefore) void client.invalidateQueries();
        openedBefore = true;
        ping = setInterval(() => {
          if (socket?.readyState === WebSocket.OPEN) socket.send('{"type":"ping"}');
        }, PING_INTERVAL_MS);
      };
      socket.onmessage = (event) => handleMessage(event.data, client);
      socket.onclose = () => {
        clearInterval(ping);
        setConnected(false);
        schedule();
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
