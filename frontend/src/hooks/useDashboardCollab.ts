import { useCallback, useEffect, useRef, useState } from 'react';
import { useAuthStore } from '@/store';

export interface PresenceMessage {
  type: 'presence';
  viewers: string[];
  count: number;
}

export interface EditMessage {
  type: 'edit' | string;
  from?: string;
  payload?: any;
}

type Listener = (msg: EditMessage) => void;

/**
 * Hook that opens a WebSocket to the dashboard collaboration channel
 * and tracks presence + broadcasts local edits to peers.
 *
 * Server endpoint: /api/v1/streaming/dashboards/{dashboard_id}
 * Auth: the JWT (the value stored under `flowminer_token`) travels in the
 * Sec-WebSocket-Protocol header as the second entry after "flowminer.jwt".
 * Keeping it out of the URL keeps it out of proxy and access logs. The server
 * derives the presence label from the token and closes unauthenticated
 * sockets with code 1008. Protocol: the server is a pure fan-out, so any JSON
 * we send reaches every other peer as {type, from, payload}, and presence
 * updates come back as {type: "presence"}.
 *
 * When the socket drops (a backend restart, a deploy, a network blip) the hook
 * reconnects with exponential backoff and sends listeners a {type:
 * "reconnected"} message so they can reload what they missed.
 */
export function useDashboardCollab(dashboardId: string | undefined) {
  const [viewers, setViewers] = useState<string[]>([]);
  const [connected, setConnected] = useState(false);
  // True while the socket is down and a retry is scheduled.
  const [reconnecting, setReconnecting] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);
  const listenersRef = useRef<Set<Listener>>(new Set());
  const user = useAuthStore((s) => s.user);

  useEffect(() => {
    if (!dashboardId) return;

    let disposed = false;
    let attempt = 0;
    let everOpened = false;
    let timer: number | undefined;

    const clearTimer = () => {
      if (timer !== undefined) {
        window.clearTimeout(timer);
        timer = undefined;
      }
    };

    const scheduleReconnect = () => {
      if (disposed || timer !== undefined) return;
      // 1 s, 2 s, 4 s ... capped at 30 s, with jitter so a restarted backend
      // doesn't get every open tab at the same instant.
      const base = Math.min(30000, 1000 * 2 ** attempt);
      attempt += 1;
      setReconnecting(true);
      timer = window.setTimeout(() => {
        timer = undefined;
        open();
      }, base * (0.5 + Math.random() * 0.5));
    };

    const open = () => {
      if (disposed) return;
      // Read the token each time. It can change while the socket is down.
      const token = localStorage.getItem('flowminer_token');
      if (!token) return; // backend closes tokenless sockets with 1008; don't churn

      const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
      const url = `${proto}://${window.location.host}/api/v1/streaming/dashboards/${encodeURIComponent(dashboardId)}`;
      let ws: WebSocket;
      try {
        ws = new WebSocket(url, ['flowminer.jwt', token]);
      } catch {
        // The constructor throws on a token with characters a subprotocol
        // can't carry. Collaboration is optional, so stay offline.
        return;
      }
      wsRef.current = ws;

      ws.onopen = () => {
        const wasReconnect = everOpened;
        everOpened = true;
        attempt = 0;
        setConnected(true);
        setReconnecting(false);
        // Peers' edits sent while the socket was down never arrived. Tell the
        // listeners so they reload. Presence comes from the server on connect.
        if (wasReconnect) {
          listenersRef.current.forEach((fn) => fn({ type: 'reconnected' }));
        }
      };
      ws.onclose = (event) => {
        if (wsRef.current === ws) wsRef.current = null;
        setConnected(false);
        setViewers([]);
        if (disposed) return;
        // 1008 means the server rejected the token. Retrying can't help.
        if (event.code === 1008) {
          setReconnecting(false);
          return;
        }
        scheduleReconnect();
      };
      // onerror is always followed by onclose, which schedules the retry.
      ws.onerror = () => {};
      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === 'presence') {
            setViewers(msg.viewers || []);
            return;
          }
          listenersRef.current.forEach((fn) => fn(msg));
        } catch {
          // ignore malformed frames
        }
      };
    };

    // Don't wait out the backoff when the browser says it can reach the
    // network again or the user comes back to the tab.
    const retryNow = () => {
      if (disposed || wsRef.current) return;
      clearTimer();
      attempt = 0;
      open();
    };
    const onVisible = () => {
      if (document.visibilityState === 'visible') retryNow();
    };
    window.addEventListener('online', retryNow);
    document.addEventListener('visibilitychange', onVisible);

    open();

    return () => {
      disposed = true;
      clearTimer();
      window.removeEventListener('online', retryNow);
      document.removeEventListener('visibilitychange', onVisible);
      wsRef.current?.close();
      wsRef.current = null;
      setConnected(false);
      setReconnecting(false);
      setViewers([]);
    };
  }, [dashboardId, user?.email]);

  const broadcast = useCallback((message: any) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(message));
    }
  }, []);

  const subscribe = useCallback((fn: Listener) => {
    listenersRef.current.add(fn);
    return () => {
      listenersRef.current.delete(fn);
    };
  }, []);

  return { viewers, connected, reconnecting, broadcast, subscribe };
}
