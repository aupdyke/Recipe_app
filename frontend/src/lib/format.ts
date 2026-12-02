import type { DisplayMode, MediaType } from "../api/types";

export function formatDuration(seconds: number | null | undefined): string {
  if (!seconds || seconds <= 0) return "—";
  if (seconds < 60) return `${seconds < 10 ? seconds.toFixed(1) : Math.round(seconds)}s`;
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

export function formatBytes(bytes: number): string {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = bytes;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toFixed(v < 10 && i > 0 ? 1 : 0)} ${units[i]}`;
}

export const MEDIA_TYPE_LABEL: Record<MediaType, string> = {
  album_art: "Album art",
  image: "Image",
  animation: "Animation",
  video: "Video",
};

export const MODE_LABEL: Record<DisplayMode, string> = {
  album: "Album",
  vinyl: "Vinyl",
  clip: "Clip",
  playlist: "Playlist",
  off: "Off",
};

export function cx(...classes: (string | false | null | undefined)[]): string {
  return classes.filter(Boolean).join(" ");
}
