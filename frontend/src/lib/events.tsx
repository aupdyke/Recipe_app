import { useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { keys } from "../api/hooks";
import type { Media, PlaybackStatus, ServerEvent } from "../api/types";

export interface ProcessingProgress {
  status: "pending" | "processing" | "ready" | "error";
  progress?: number;
  error?: string;
}

interface EventsState {
  connected: boolean;
  processing: Record<string, ProcessingProgress>;
  lastError: { message: string; media_id: string | null; at: number } | null;
}

const EventsContext = createContext<EventsState>({ connected: false, processing: {}, lastError: null });

export function wsUrl(path: string): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}${path}`;
}

/** Single shared WebSocket that keeps React Query caches fresh. */
export function EventsProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [state, setState] = useState<EventsState>({ connected: false, processing: {}, lastError: null });
  const retry = useRef(0);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: number | undefined;
    let closed = false;

    const connect = () => {
      ws = new WebSocket(wsUrl("/ws/events"));
      ws.onopen = () => {
        retry.current = 0;
        setState((s) => ({ ...s, connected: true }));
        qc.invalidateQueries();
      };
      ws.onclose = () => {
        setState((s) => ({ ...s, connected: false }));
        if (closed) return;
        const delay = Math.min(10_000, 500 * 2 ** retry.current++);
        timer = window.setTimeout(connect, delay);
      };
      ws.onmessage = (msg) => {
        let ev: ServerEvent;
        try {
          ev = JSON.parse(msg.data);
        } catch {
          return;
        }
        handle(ev);
      };
    };

    const handle = (ev: ServerEvent) => {
      switch (ev.type) {
        case "hello":
          qc.setQueryData(keys.playback, (ev.data as { playback: PlaybackStatus }).playback);
          break;
        case "playback.state":
          qc.setQueryData(keys.playback, ev.data as unknown as PlaybackStatus);
          break;
        case "playback.error":
          setState((s) => ({ ...s, lastError: { ...(ev.data as { message: string; media_id: string | null }), at: Date.now() } }));
          break;
        case "processing.progress": {
          const d = ev.data as unknown as ProcessingProgress & { media_id: string };
          setState((s) => ({ ...s, processing: { ...s.processing, [d.media_id]: d } }));
          if (d.status === "ready" || d.status === "error") {
            qc.invalidateQueries({ queryKey: keys.media });
            qc.invalidateQueries({ queryKey: keys.mediaItem(d.media_id) });
          } else {
            qc.setQueryData<Media[]>(keys.media, (old) =>
              old?.map((m) => (m.id === d.media_id ? { ...m, processing_status: d.status } : m)),
            );
          }
          break;
        }
        case "media.updated":
        case "media.deleted":
          qc.invalidateQueries({ queryKey: keys.media });
          if (ev.type === "media.deleted") qc.invalidateQueries({ queryKey: keys.playlists });
          break;
        case "playlist.updated":
        case "playlist.deleted":
          qc.invalidateQueries({ queryKey: keys.playlists });
          break;
        case "display.settings":
          qc.invalidateQueries({ queryKey: keys.display });
          break;
        case "integration.updated":
        case "integration.now_playing":
          qc.invalidateQueries({ queryKey: keys.integrations });
          break;
      }
    };

    connect();
    return () => {
      closed = true;
      window.clearTimeout(timer);
      ws?.close();
    };
  }, [qc]);

  return <EventsContext.Provider value={state}>{children}</EventsContext.Provider>;
}

export function useEvents() {
  return useContext(EventsContext);
}
