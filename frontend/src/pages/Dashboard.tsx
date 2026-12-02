import { Disc, Disc3, Film, ListMusic, Pause, Play, Power, SkipBack, SkipForward, Square, Sun } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router";
import {
  useDisplaySettings,
  useIntegrations,
  useMediaList,
  usePlaybackCommand,
  usePlaybackStatus,
  usePlaylists,
  useSelectMedia,
  useSetBrightness,
  useSetMode,
} from "../api/hooks";
import type { DisplayMode } from "../api/types";
import { LivePreview } from "../components/LivePreview";
import { MediaThumb } from "../components/MediaCard";
import { useToast } from "../components/Toasts";
import { IconButton, Slider, StatusDot } from "../components/ui";
import { cx, MODE_LABEL } from "../lib/format";

const MODES: { mode: DisplayMode; icon: typeof Disc }[] = [
  { mode: "album", icon: Disc },
  { mode: "vinyl", icon: Disc3 },
  { mode: "clip", icon: Film },
  { mode: "playlist", icon: ListMusic },
  { mode: "off", icon: Power },
];

export function Dashboard() {
  const { data: pb } = usePlaybackStatus(4_000);
  const { data: settings } = useDisplaySettings();
  const { data: media } = useMediaList();
  const { data: playlists } = usePlaylists();
  const { data: integrations } = useIntegrations();
  const command = usePlaybackCommand();
  const setMode = useSetMode();
  const setBrightness = useSetBrightness();
  const select = useSelectMedia();
  const toast = useToast();

  const [brightness, setLocalBrightness] = useState(60);
  useEffect(() => {
    if (settings) setLocalBrightness(settings.brightness);
  }, [settings]);

  const current = media?.find((m) => m.id === (pb?.media_id ?? pb?.artwork_media_id));
  const playlist = playlists?.find((p) => p.id === pb?.playlist_id);
  const np = integrations?.now_playing;
  const playing = pb?.status === "playing";
  const onError = (e: Error) => toast(e.message, "error");

  const title =
    pb?.mode === "off"
      ? "Display off"
      : (pb?.mode === "album" || pb?.mode === "vinyl") && pb.live_artwork && np?.track
        ? np.track
        : (pb?.title ?? current?.title ?? (pb?.mode === "vinyl" ? "Vinyl" : pb?.mode === "album" ? "Album artwork" : "Nothing playing"));
  const subtitle =
    (pb?.mode === "album" || pb?.mode === "vinyl") && pb.live_artwork && np
      ? [np.artist, np.album].filter(Boolean).join(" — ")
      : pb?.mode === "playlist" && playlist
        ? `${playlist.name} · ${pb.index + 1} of ${pb.item_count}`
        : (current?.metadata.artist as string | undefined) ?? "";

  const quick = (media ?? []).filter((m) => m.processing_status === "ready").slice(0, 8);

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)]">
      {/* Preview */}
      <section className="card p-4 sm:p-5">
        <LivePreview brightness={brightness} />
        <div className="mt-5 flex items-center gap-4">
          <Sun className="h-4 w-4 shrink-0 text-muted" />
          <div className="flex-1">
            <Slider
              label="Brightness"
              value={brightness}
              min={0}
              max={100}
              onChange={setLocalBrightness}
              onCommit={(v) => setBrightness.mutate(v, { onError })}
              format={(v) => `${v}%`}
            />
          </div>
        </div>
      </section>

      <div className="flex flex-col gap-6">
        {/* Now playing */}
        <section className="card p-5">
          <div className="label mb-4 flex items-center justify-between">
            <span>Now playing</span>
            <span className="normal-case tracking-normal">
              {pb ? `${MODE_LABEL[pb.mode]} · ${pb.status}` : "…"}
            </span>
          </div>
          <div className="flex items-center gap-4">
            <div className="w-20 shrink-0">
              {current ? (
                <MediaThumb media={current} />
              ) : (
                <div className="aspect-square rounded-[10px] bg-raised" />
              )}
            </div>
            <div className="min-w-0">
              <div className="truncate text-lg font-semibold">{title}</div>
              <div className="truncate text-sm text-muted">{subtitle || " "}</div>
              {pb?.error && <div className="mt-1 truncate text-xs text-danger">{pb.error}</div>}
            </div>
          </div>

          <div className="mt-6 flex items-center justify-center gap-3">
            <IconButton label="Previous" onClick={() => command.mutate("previous", { onError })}>
              <SkipBack className="h-5 w-5" />
            </IconButton>
            <IconButton
              label={playing ? "Pause" : "Play"}
              active
              className="h-14 w-14"
              onClick={() => command.mutate(playing ? "pause" : "resume", { onError })}
            >
              {playing ? <Pause className="h-6 w-6" /> : <Play className="ml-0.5 h-6 w-6" />}
            </IconButton>
            <IconButton label="Next" onClick={() => command.mutate("next", { onError })}>
              <SkipForward className="h-5 w-5" />
            </IconButton>
            <IconButton label="Stop" onClick={() => command.mutate("stop", { onError })}>
              <Square className="h-4 w-4" />
            </IconButton>
          </div>
        </section>

        {/* Modes */}
        <section className="card p-5">
          <div className="label mb-3">Mode</div>
          <div className="grid grid-cols-5 gap-2">
            {MODES.map(({ mode, icon: Icon }) => (
              <button
                key={mode}
                onClick={() => setMode.mutate({ mode }, { onError })}
                aria-pressed={pb?.mode === mode}
                className={cx(
                  "flex flex-col items-center gap-2 rounded-xl border py-3 text-xs transition",
                  pb?.mode === mode ? "border-fg/60 bg-raised text-fg" : "border-line text-muted hover:border-line-strong hover:text-fg",
                )}
              >
                <Icon className="h-5 w-5" />
                {MODE_LABEL[mode]}
              </button>
            ))}
          </div>
        </section>

        {/* Status */}
        <section className="card grid grid-cols-2 gap-3 p-5 text-xs">
          <StatusDot
            ok={!!pb?.display.hardware_connected || !pb?.display.hardware_mode}
            label={pb?.display.hardware_mode ? (pb.display.hardware_connected ? "LED matrix connected" : "LED matrix offline") : "Simulator mode"}
          />
          <StatusDot ok={!!pb?.display.renderer_alive} label={`Renderer ${pb?.display.renderer_alive ? "running" : "stopped"}`} />
          <span className="text-muted">
            {pb?.status === "playing" ? (pb.fps > 3 ? `Rendering ${pb.fps.toFixed(0)} fps` : "Still image") : ""}
          </span>
          <span className="text-muted">
            {np?.is_playing ? `Listening via ${np.provider}` : integrations?.integrations.some((i) => i.connected) ? "Music idle" : <Link className="underline-offset-2 hover:underline" to="/integrations">Connect music</Link>}
          </span>
          {pb?.display.hardware_error && <span className="col-span-2 text-danger">{pb.display.hardware_error}</span>}
        </section>
      </div>

      {/* Quick picks */}
      {quick.length > 0 && (
        <section className="lg:col-span-2">
          <div className="mb-3 flex items-center justify-between">
            <div className="label">Show on frame</div>
            <Link to="/library" className="text-xs text-muted hover:text-fg">
              View library
            </Link>
          </div>
          <div className="grid grid-cols-4 gap-3 sm:grid-cols-8">
            {quick.map((m) => (
              <button
                key={m.id}
                onClick={() => select.mutate(m.id, { onError })}
                title={m.title}
                className={cx("rounded-[12px] p-0.5 transition", pb?.media_id === m.id ? "ring-1 ring-fg/70" : "hover:ring-1 hover:ring-line-strong")}
              >
                <MediaThumb media={m} />
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
