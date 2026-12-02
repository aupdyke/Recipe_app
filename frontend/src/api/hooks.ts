import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";
import type {
  AuthStatus,
  DisplayMode,
  DisplaySettings,
  IntegrationsResponse,
  Media,
  PlaybackStatus,
  Playlist,
  ProcessingSettings,
  SystemInfo,
} from "./types";

export const keys = {
  media: ["media"] as const,
  mediaItem: (id: string) => ["media", id] as const,
  playlists: ["playlists"] as const,
  playlist: (id: string) => ["playlists", id] as const,
  playback: ["playback"] as const,
  display: ["display-settings"] as const,
  integrations: ["integrations"] as const,
  system: ["system"] as const,
  auth: ["auth"] as const,
};

export function useAuthStatus() {
  return useQuery({ queryKey: keys.auth, queryFn: () => api.get<AuthStatus>("/api/auth/status"), staleTime: 60_000 });
}

export function useMediaList() {
  return useQuery({ queryKey: keys.media, queryFn: () => api.get<Media[]>("/api/media") });
}

export function useMedia(id: string | undefined) {
  return useQuery({
    queryKey: keys.mediaItem(id ?? ""),
    queryFn: () => api.get<Media>(`/api/media/${id}`),
    enabled: !!id,
  });
}

export function usePlaylists() {
  return useQuery({ queryKey: keys.playlists, queryFn: () => api.get<Playlist[]>("/api/playlists") });
}

export function usePlaybackStatus(refetchMs = 15_000) {
  return useQuery({
    queryKey: keys.playback,
    queryFn: () => api.get<PlaybackStatus>("/api/playback/status"),
    refetchInterval: refetchMs, // WebSocket pushes changes; polling only refreshes live stats (fps)
  });
}

export function useDisplaySettings() {
  return useQuery({ queryKey: keys.display, queryFn: () => api.get<DisplaySettings>("/api/display/settings") });
}

export function useIntegrations() {
  return useQuery({ queryKey: keys.integrations, queryFn: () => api.get<IntegrationsResponse>("/api/integrations") });
}

export function useSystemInfo() {
  return useQuery({ queryKey: keys.system, queryFn: () => api.get<SystemInfo>("/api/system/info"), staleTime: 30_000 });
}

// ---------------------------------------------------------------- mutations

export function usePlaybackCommand() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (cmd: "pause" | "resume" | "stop" | "next" | "previous" | "play") =>
      api.post(`/api/playback/${cmd}`),
    onSettled: () => qc.invalidateQueries({ queryKey: keys.playback }),
  });
}

export function useSelectMedia() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post(`/api/playback/select/${id}`),
    onSettled: () => qc.invalidateQueries({ queryKey: keys.playback }),
  });
}

export function useSetMode() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { mode: DisplayMode; media_id?: string | null }) => api.post("/api/display/mode", body),
    onSettled: () => {
      qc.invalidateQueries({ queryKey: keys.playback });
      qc.invalidateQueries({ queryKey: keys.display });
    },
  });
}

export function useSetBrightness() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (brightness: number) => api.post<{ brightness: number }>("/api/display/brightness", { brightness }),
    onSuccess: (data) => {
      qc.setQueryData<DisplaySettings>(keys.display, (old) => (old ? { ...old, brightness: data.brightness } : old));
    },
  });
}

export function useUpdateDisplaySettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Partial<DisplaySettings>) => api.put<DisplaySettings>("/api/display/settings", body),
    onSuccess: (data) => qc.setQueryData(keys.display, data),
  });
}

export function useUpdateMedia() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string; title?: string; media_type?: string; loop?: boolean; artist?: string; album?: string }) =>
      api.put<Media>(`/api/media/${id}`, body),
    onSuccess: (m) => {
      qc.setQueryData(keys.mediaItem(m.id), m);
      qc.invalidateQueries({ queryKey: keys.media });
    },
  });
}

export function useDeleteMedia() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.del(`/api/media/${id}`),
    onSettled: () => {
      qc.invalidateQueries({ queryKey: keys.media });
      qc.invalidateQueries({ queryKey: keys.playlists });
    },
  });
}

export function useProcessMedia() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, settings }: { id: string; settings: ProcessingSettings }) =>
      api.post<Media>(`/api/media/${id}/process`, settings),
    onSuccess: (m) => {
      qc.setQueryData(keys.mediaItem(m.id), m);
      qc.invalidateQueries({ queryKey: keys.media });
    },
  });
}

export interface PlaylistInput {
  name?: string;
  loop?: boolean;
  shuffle?: boolean;
  transition_type?: string | null;
  transition_duration?: number | null;
  default_item_duration?: number;
  items?: { media_id: string; duration: number | null }[];
}

export function useCreatePlaylist() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: PlaylistInput & { name: string }) => api.post<Playlist>("/api/playlists", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.playlists }),
  });
}

export function useUpdatePlaylist() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: PlaylistInput & { id: string }) => api.put<Playlist>(`/api/playlists/${id}`, body),
    onMutate: async ({ id, ...body }) => {
      // Optimistic reorder so drag-and-drop feels instant
      await qc.cancelQueries({ queryKey: keys.playlists });
      const prev = qc.getQueryData<Playlist[]>(keys.playlists);
      if (prev && body.items) {
        qc.setQueryData<Playlist[]>(keys.playlists, (old) =>
          old?.map((p) => {
            if (p.id !== id) return p;
            const byMedia = new Map(p.items.map((i) => [i.media_id, i]));
            return {
              ...p,
              ...body,
              items: body.items!.map((it, idx) => ({
                ...(byMedia.get(it.media_id) ?? { id: `tmp-${idx}`, media: null }),
                media_id: it.media_id,
                duration: it.duration,
                position: idx,
              })),
            } as Playlist;
          }),
        );
      }
      return { prev };
    },
    onError: (_e, _v, ctx) => ctx?.prev && qc.setQueryData(keys.playlists, ctx.prev),
    onSettled: () => qc.invalidateQueries({ queryKey: keys.playlists }),
  });
}

export function useDeletePlaylist() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.del(`/api/playlists/${id}`),
    onSettled: () => qc.invalidateQueries({ queryKey: keys.playlists }),
  });
}

export function usePlayPlaylist() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, start_index = 0 }: { id: string; start_index?: number }) =>
      api.post(`/api/playlists/${id}/play`, { start_index }),
    onSettled: () => qc.invalidateQueries({ queryKey: keys.playback }),
  });
}
