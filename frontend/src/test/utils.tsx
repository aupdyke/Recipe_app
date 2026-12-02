import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";
import type { Media, PlaybackStatus, Playlist } from "../api/types";
import { ToastProvider } from "../components/Toasts";

export class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onmessage: ((e: { data: unknown }) => void) | null = null;
  binaryType = "blob";
  constructor(public url: string) {
    FakeWebSocket.instances.push(this);
  }
  close() {}
  send() {}
}

export type Route = (url: string, init?: RequestInit) => unknown;

/** Install a fetch mock answering by "METHOD path" prefix. Returns the spy. */
export function mockFetch(routes: Record<string, unknown | Route>) {
  const spy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input.toString();
    const method = (init?.method ?? "GET").toUpperCase();
    const path = url.split("?")[0];
    const key = Object.keys(routes).find((k) => k === `${method} ${path}`) ?? Object.keys(routes).find((k) => k === path);
    if (!key) return new Response(JSON.stringify({ detail: "not mocked" }), { status: 404, headers: { "content-type": "application/json" } });
    const value = routes[key];
    const body = typeof value === "function" ? (value as Route)(url, init) : value;
    return new Response(JSON.stringify(body ?? {}), { status: 200, headers: { "content-type": "application/json" } });
  });
  vi.stubGlobal("fetch", spy);
  vi.stubGlobal("WebSocket", FakeWebSocket);
  return spy;
}

export function renderWithProviders(ui: ReactNode, route = "/") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

export function media(overrides: Partial<Media> = {}): Media {
  return {
    id: "media_1",
    title: "Sunset Grid",
    original_filename: "sunset.png",
    source_format: "png",
    media_type: "album_art",
    width: 64,
    height: 64,
    fps: 0,
    frame_count: 1,
    duration: 0,
    loop: true,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    processing_status: "ready",
    processing_error: null,
    metadata: {},
    thumbnail_url: "/api/media/media_1/thumbnail",
    preview_url: "/api/media/media_1/preview",
    source_thumbnail_url: null,
    has_original: true,
    ...overrides,
  };
}

export function playback(overrides: Partial<PlaybackStatus> = {}): PlaybackStatus {
  return {
    status: "playing",
    mode: "clip",
    media_id: "media_1",
    title: "Sunset Grid",
    playlist_id: null,
    index: 0,
    item_count: 1,
    brightness: 60,
    speed: 1,
    error: null,
    fps: 12,
    artwork_media_id: null,
    live_artwork: false,
    display: {
      driver: "simulator",
      connected: true,
      width: 64,
      height: 64,
      brightness: 60,
      rotation: 0,
      hardware_mode: false,
      hardware_connected: false,
      hardware_error: null,
      renderer_alive: true,
      renderer_restarts: 0,
    },
    ...overrides,
  };
}

export function playlist(overrides: Partial<Playlist> = {}): Playlist {
  return {
    id: "pl_1",
    name: "Evening",
    loop: true,
    shuffle: false,
    transition_type: null,
    transition_duration: null,
    default_item_duration: 10,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    items: [],
    total_duration: 0,
    ...overrides,
  };
}
