export type MediaType = "album_art" | "image" | "animation" | "video";
export type ProcessingStatus = "pending" | "processing" | "ready" | "error";
export type DisplayMode = "album" | "vinyl" | "clip" | "playlist" | "off";
export type TransitionType = "none" | "fade" | "slide" | "wipe";

export interface ProcessingSettings {
  fit: "fill" | "fit";
  crop_x: number;
  crop_y: number;
  zoom: number;
  background: string;
  resample: "lanczos" | "box" | "nearest";
  brightness: number;
  contrast: number;
  saturation: number;
  gamma: number;
  dither: "none" | "floyd_steinberg" | "ordered";
  color_depth: number;
  fps: number | null;
  start_time: number;
  end_time: number | null;
  loop: boolean;
}

export const DEFAULT_PROCESSING: ProcessingSettings = {
  fit: "fill",
  crop_x: 0.5,
  crop_y: 0.5,
  zoom: 1,
  background: "#000000",
  resample: "lanczos",
  brightness: 1,
  contrast: 1,
  saturation: 1,
  gamma: 1,
  dither: "none",
  color_depth: 8,
  fps: null,
  start_time: 0,
  end_time: null,
  loop: true,
};

export interface Media {
  id: string;
  title: string;
  original_filename: string;
  source_format: string;
  media_type: MediaType;
  width: number;
  height: number;
  fps: number;
  frame_count: number;
  duration: number;
  loop: boolean;
  created_at: string;
  updated_at: string;
  processing_status: ProcessingStatus;
  processing_error: string | null;
  metadata: {
    processing?: Partial<ProcessingSettings>;
    artist?: string;
    album?: string;
    tags?: string[];
    imported?: boolean;
    size_bytes?: number;
    [key: string]: unknown;
  };
  thumbnail_url: string | null;
  preview_url: string | null;
  source_thumbnail_url: string | null;
  has_original: boolean;
}

export interface PlaylistItem {
  id: string;
  media_id: string;
  position: number;
  duration: number | null;
  media: Media | null;
}

export interface Playlist {
  id: string;
  name: string;
  loop: boolean;
  shuffle: boolean;
  transition_type: TransitionType | null;
  transition_duration: number | null;
  default_item_duration: number;
  created_at: string;
  updated_at: string;
  items: PlaylistItem[];
  total_duration: number;
}

export interface DisplayStatus {
  driver: string;
  connected: boolean;
  width: number;
  height: number;
  brightness: number;
  rotation: number;
  hardware_mode: boolean;
  hardware_connected: boolean;
  hardware_error: string | null;
  renderer_alive: boolean;
  renderer_restarts: number;
}

export interface PlaybackStatus {
  status: "playing" | "paused" | "stopped";
  mode: DisplayMode;
  media_id: string | null;
  title: string | null;
  playlist_id: string | null;
  index: number;
  item_count: number;
  brightness: number;
  speed: number;
  error: string | null;
  fps: number;
  artwork_media_id: string | null;
  live_artwork: boolean;
  display: DisplayStatus;
}

export interface DisplaySettings {
  brightness: number;
  default_mode: "last" | DisplayMode;
  animation_speed: number;
  default_playlist: string | null;
  transition_type: TransitionType;
  transition_duration: number;
  rotation: 0 | 90 | 180 | 270;
  vinyl_rpm: number;
  vinyl_show_progress: boolean;
  auto_album_artwork: boolean;
  album_media_id: string | null;
  vinyl_label_media_id: string | null;
}

export interface NowPlaying {
  provider: string;
  is_playing: boolean;
  track: string | null;
  artist: string | null;
  album: string | null;
  artwork_url: string | null;
  artwork_media_id: string | null;
  progress_ms: number | null;
  duration_ms: number | null;
  progress: number | null;
  fetched_at: number;
}

export interface Integration {
  provider: string;
  name: string;
  description: string;
  auth_type: "oauth" | "api_key" | "manual";
  capabilities: string[];
  configured: boolean;
  connected: boolean;
  account_name: string | null;
  setup_hint: string | null;
  last_sync: string | null;
  last_error: string | null;
  active: boolean;
  now_playing?: NowPlaying;
}

export interface IntegrationsResponse {
  integrations: Integration[];
  now_playing: NowPlaying | null;
  redirect_uri: string;
}

export interface SystemInfo {
  version: string;
  platform: Record<string, string>;
  display_driver: string;
  processing_role: "full" | "light";
  video_processing: boolean;
  ffmpeg_available: boolean;
  auth_enabled: boolean;
  max_upload_mb: number;
  data_dir: string;
  disk: { total: number; free: number };
  uptime: number;
  cpu_temp_c?: number;
}

export interface AuthStatus {
  auth_enabled: boolean;
  authenticated: boolean;
}

export interface ServerEvent<T = Record<string, unknown>> {
  type: string;
  data: T;
  ts?: number;
}
