import { AlertTriangle, Clapperboard, Disc, Film, Image as ImageIcon } from "lucide-react";
import { useState, type ReactNode } from "react";
import type { Media } from "../api/types";
import { useEvents } from "../lib/events";
import { cx, formatDuration, MEDIA_TYPE_LABEL } from "../lib/format";

export const TYPE_ICON = {
  album_art: Disc,
  image: ImageIcon,
  animation: Film,
  video: Clapperboard,
};

/** Square artwork tile. Shows the LED (64×64) render; hovering an animation plays its preview. */
export function MediaThumb({ media, view = "led", className }: { media: Media; view?: "led" | "original"; className?: string }) {
  const [hover, setHover] = useState(false);
  const { processing } = useEvents();
  const progress = processing[media.id];
  const Icon = TYPE_ICON[media.media_type];

  let content: ReactNode;
  if (media.processing_status === "ready" && media.thumbnail_url) {
    const animated = media.frame_count > 1 && hover && media.preview_url;
    const src = view === "original" && media.source_thumbnail_url ? media.source_thumbnail_url : animated ? media.preview_url! : media.thumbnail_url;
    content = (
      <img
        src={src}
        alt=""
        loading="lazy"
        draggable={false}
        className={cx("h-full w-full object-cover", view === "led" && "pixelated")}
      />
    );
  } else if (media.processing_status === "error") {
    content = (
      <div className="flex h-full flex-col items-center justify-center gap-2 p-3 text-center text-danger">
        <AlertTriangle className="h-5 w-5" />
        <span className="line-clamp-3 text-[11px] leading-snug">{media.processing_error ?? "Processing failed"}</span>
      </div>
    );
  } else {
    const pct = Math.round((progress?.progress ?? 0) * 100);
    content = (
      <div className="flex h-full flex-col items-center justify-center gap-3 text-muted">
        <Icon className="h-5 w-5 animate-pulse" />
        <div className="h-1 w-2/3 overflow-hidden rounded-full bg-line">
          <div className="h-full bg-fg transition-all" style={{ width: `${Math.max(4, pct)}%` }} />
        </div>
        <span className="text-[11px]">{media.processing_status === "pending" ? "Queued" : `Converting ${pct}%`}</span>
      </div>
    );
  }

  return (
    <div
      className={cx("relative aspect-square overflow-hidden rounded-[10px] bg-[#070707]", className)}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
    >
      {content}
    </div>
  );
}

export function MediaCard({
  media,
  view,
  selected,
  playing,
  onClick,
  actions,
}: {
  media: Media;
  view?: "led" | "original";
  selected?: boolean;
  playing?: boolean;
  onClick?: () => void;
  actions?: ReactNode;
}) {
  const Icon = TYPE_ICON[media.media_type];
  return (
    <div
      className={cx(
        "group relative rounded-[var(--radius-card)] border bg-panel p-2 transition",
        selected ? "border-fg/60" : "border-line hover:border-line-strong",
      )}
    >
      <button className="block w-full text-left" onClick={onClick} aria-label={`Open ${media.title}`}>
        <MediaThumb media={media} view={view} />
        <div className="px-1 pb-1 pt-2.5">
          <div className="flex items-center gap-1.5">
            {playing && <span className="h-1.5 w-1.5 shrink-0 animate-pulse rounded-full bg-accent" aria-label="Now playing" />}
            <span className="truncate text-sm font-medium">{media.title}</span>
          </div>
          <div className="mt-0.5 flex items-center gap-1.5 text-xs text-muted">
            <Icon className="h-3 w-3" />
            <span>{MEDIA_TYPE_LABEL[media.media_type]}</span>
            {media.frame_count > 1 && <span className="text-faint">· {formatDuration(media.duration)}</span>}
          </div>
        </div>
      </button>
      {actions && (
        <div className="absolute right-3 top-3 flex gap-1 opacity-100 transition md:opacity-0 md:group-hover:opacity-100">{actions}</div>
      )}
    </div>
  );
}
