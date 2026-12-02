import { ChevronLeft, RotateCw, Save } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { fetchFrames, fetchLivePreview, type FrameSet } from "../api/client";
import { useMedia, useProcessMedia, useSelectMedia } from "../api/hooks";
import { DEFAULT_PROCESSING, type Media, type ProcessingSettings } from "../api/types";
import { FramePlayer } from "../components/FramePlayer";
import { useToast } from "../components/Toasts";
import { Button, ErrorNote, Segmented, Slider, Spinner, Toggle } from "../components/ui";
import { useEvents } from "../lib/events";

export function Editor() {
  const { id } = useParams();
  const { data: media, isLoading } = useMedia(id);
  if (isLoading || !media) {
    return (
      <div className="flex justify-center py-24">
        <Spinner />
      </div>
    );
  }
  return <EditorInner key={media.id} media={media} />;
}

function EditorInner({ media }: { media: Media }) {
  const saved = useMemo<ProcessingSettings>(
    () => ({ ...DEFAULT_PROCESSING, ...(media.metadata.processing ?? {}) }),
    [media.metadata.processing],
  );
  const [s, setS] = useState<ProcessingSettings>(saved);
  const [preview, setPreview] = useState<FrameSet | null>(null);
  const [savedFrames, setSavedFrames] = useState<FrameSet | null>(null);
  const [compare, setCompare] = useState<"after" | "before">("after");
  const [look, setLook] = useState<"led" | "pixel">("led");
  const [error, setError] = useState<string | null>(null);
  const [rendering, setRendering] = useState(false);
  const process = useProcessMedia();
  const select = useSelectMedia();
  const toast = useToast();
  const navigate = useNavigate();
  const { processing } = useEvents();
  const progress = processing[media.id];

  const animated = media.source_format === "gif" || media.media_type === "video" || media.media_type === "animation";
  const isVideo = ["mp4", "webm"].includes(media.source_format) || media.media_type === "video";
  const canEdit = media.has_original;
  const dirty = JSON.stringify(s) !== JSON.stringify(saved);
  const set = <K extends keyof ProcessingSettings>(k: K, v: ProcessingSettings[K]) => setS((p) => ({ ...p, [k]: v }));

  // Saved (processed) output
  useEffect(() => {
    if (media.processing_status !== "ready") return;
    fetchFrames(media.id, media.updated_at).then(setSavedFrames).catch(() => setSavedFrames(null));
  }, [media.id, media.updated_at, media.processing_status]);

  // Live preview of unsaved settings, debounced
  useEffect(() => {
    if (!canEdit) return;
    const ctrl = new AbortController();
    const t = window.setTimeout(() => {
      setRendering(true);
      fetchLivePreview(media.id, s, ctrl.signal)
        .then((f) => {
          setPreview(f);
          setError(null);
        })
        .catch((e) => e.name !== "AbortError" && setError(e.message))
        .finally(() => setRendering(false));
    }, 180);
    return () => {
      window.clearTimeout(t);
      ctrl.abort();
    };
  }, [s, media.id, canEdit]);

  const save = () =>
    process.mutate(
      { id: media.id, settings: s },
      { onSuccess: () => toast("Processing with new settings…"), onError: (e) => toast(e.message, "error") },
    );

  const shown = compare === "before" || !canEdit ? savedFrames : (preview ?? savedFrames);
  const busy = progress && (progress.status === "processing" || progress.status === "pending");

  return (
    <div>
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <Link to="/library" className="rounded-full p-2 text-muted hover:bg-raised hover:text-fg" aria-label="Back to library">
            <ChevronLeft className="h-5 w-5" />
          </Link>
          <div>
            <h1 className="text-xl font-semibold tracking-tight">{media.title}</h1>
            <p className="text-sm text-muted">64 × 64 editor</p>
          </div>
        </div>
        <div className="flex gap-2">
          <Button variant="ghost" icon={<RotateCw className="h-4 w-4" />} onClick={() => setS(DEFAULT_PROCESSING)} disabled={!canEdit}>
            Reset
          </Button>
          <Button
            onClick={() => select.mutate(media.id, { onSuccess: () => navigate("/") })}
            disabled={media.processing_status !== "ready"}
          >
            Display
          </Button>
          <Button variant="primary" icon={<Save className="h-4 w-4" />} onClick={save} loading={process.isPending || !!busy} disabled={!canEdit || !dirty}>
            {busy ? `Processing ${Math.round((progress?.progress ?? 0) * 100)}%` : "Save"}
          </Button>
        </div>
      </div>

      {!canEdit && (
        <div className="mb-6">
          <ErrorNote>
            This item was imported as a processed bundle, so its original isn't on this device. Re-process it on the computer that created it.
          </ErrorNote>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_380px]">
        <div className="space-y-6">
          <section className="card p-4 sm:p-5">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <div className="w-48">
                <Segmented
                  size="sm"
                  ariaLabel="Compare"
                  value={compare}
                  onChange={setCompare}
                  options={[
                    { value: "after", label: dirty ? "Preview" : "Current" },
                    { value: "before", label: "Saved" },
                  ]}
                />
              </div>
              <div className="flex items-center gap-3">
                {rendering && <Spinner />}
                <div className="w-36">
                  <Segmented size="sm" ariaLabel="Preview style" value={look} onChange={setLook} options={[{ value: "led", label: "LED" }, { value: "pixel", label: "Pixels" }]} />
                </div>
              </div>
            </div>
            <div className="mx-auto max-w-[560px]">
              <FramePlayer frames={shown} look={look} />
            </div>
            {error && <div className="mt-3"><ErrorNote>{error}</ErrorNote></div>}
            {animated && preview && compare === "after" && canEdit && (
              <p className="mt-3 text-center text-xs text-faint">Preview shows the first {preview.frames.length} frames.</p>
            )}
          </section>

          {canEdit && (
            <section className="card p-4 sm:p-5">
              <div className="label mb-3">Framing</div>
              <CropView media={media} s={s} onChange={(x, y) => setS((p) => ({ ...p, crop_x: x, crop_y: y }))} />
              <p className="mt-2 text-xs text-faint">Drag the frame to choose what fills the display.</p>
            </section>
          )}
        </div>

        <aside className={`card h-fit space-y-6 p-5 ${!canEdit ? "pointer-events-none opacity-40" : ""}`}>
          <Group title="Fit">
            <Segmented
              ariaLabel="Fit mode"
              value={s.fit}
              onChange={(v) => set("fit", v)}
              options={[
                { value: "fill", label: "Fill (crop)" },
                { value: "fit", label: "Fit (letterbox)" },
              ]}
            />
            <Slider label="Zoom" value={s.zoom} min={1} max={4} step={0.05} onChange={(v) => set("zoom", v)} format={(v) => `${v.toFixed(2)}×`} />
            {s.fit === "fit" && (
              <label className="flex items-center justify-between text-xs text-muted">
                Letterbox colour
                <input type="color" value={s.background} onChange={(e) => set("background", e.target.value)} className="h-7 w-12 cursor-pointer rounded border border-line bg-transparent" />
              </label>
            )}
            <label className="block text-xs text-muted">
              Resampling
              <select className="input mt-1.5" value={s.resample} onChange={(e) => set("resample", e.target.value as ProcessingSettings["resample"])}>
                <option value="lanczos">Smooth (Lanczos)</option>
                <option value="box">Averaged (Box)</option>
                <option value="nearest">Pixel art (Nearest)</option>
              </select>
            </label>
          </Group>

          <Group title="Colour">
            <Slider label="Brightness" value={s.brightness} min={0.2} max={2} step={0.05} onChange={(v) => set("brightness", v)} format={(v) => v.toFixed(2)} />
            <Slider label="Contrast" value={s.contrast} min={0.2} max={2.5} step={0.05} onChange={(v) => set("contrast", v)} format={(v) => v.toFixed(2)} />
            <Slider label="Saturation" value={s.saturation} min={0} max={2.5} step={0.05} onChange={(v) => set("saturation", v)} format={(v) => v.toFixed(2)} />
            <Slider label="Gamma" value={s.gamma} min={0.4} max={2.2} step={0.05} onChange={(v) => set("gamma", v)} format={(v) => v.toFixed(2)} />
          </Group>

          <Group title="Dithering">
            <Segmented
              size="sm"
              ariaLabel="Dithering"
              value={s.dither}
              onChange={(v) => set("dither", v)}
              options={[
                { value: "none", label: "None" },
                { value: "ordered", label: "Ordered" },
                { value: "floyd_steinberg", label: "Diffusion" },
              ]}
            />
            <Slider
              label="Colour depth"
              value={s.color_depth}
              min={2}
              max={8}
              onChange={(v) => set("color_depth", v)}
              format={(v) => `${v} bit`}
              disabled={s.dither === "none" && s.color_depth === 8 ? false : false}
            />
          </Group>

          {animated && (
            <Group title="Motion">
              <div className="flex items-center justify-between text-xs text-muted">
                <span>{isVideo ? "Frame rate" : "Keep original GIF timing"}</span>
                {!isVideo && <Toggle label="Keep original timing" checked={s.fps === null} onChange={(v) => set("fps", v ? null : 12)} />}
              </div>
              {(isVideo || s.fps !== null) && (
                <Slider label="Frames per second" value={s.fps ?? 12} min={2} max={30} onChange={(v) => set("fps", v)} format={(v) => `${v} fps`} />
              )}
              {isVideo && (
                <div className="grid grid-cols-2 gap-3">
                  <label className="text-xs text-muted">
                    Start (s)
                    <input type="number" min={0} step={0.1} className="input mt-1.5" value={s.start_time} onChange={(e) => set("start_time", Math.max(0, Number(e.target.value)))} />
                  </label>
                  <label className="text-xs text-muted">
                    End (s)
                    <input
                      type="number"
                      min={0}
                      step={0.1}
                      className="input mt-1.5"
                      placeholder="auto"
                      value={s.end_time ?? ""}
                      onChange={(e) => set("end_time", e.target.value === "" ? null : Number(e.target.value))}
                    />
                  </label>
                </div>
              )}
              <label className="flex items-center justify-between text-xs text-muted">
                Loop
                <Toggle label="Loop" checked={s.loop} onChange={(v) => set("loop", v)} />
              </label>
            </Group>
          )}
        </aside>
      </div>
    </div>
  );
}

function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="space-y-4">
      <div className="label">{title}</div>
      {children}
    </div>
  );
}

/** Original image with a draggable crop window matching the backend's crop math. */
function CropView({ media, s, onChange }: { media: Media; s: ProcessingSettings; onChange: (x: number, y: number) => void }) {
  const [dims, setDims] = useState<{ w: number; h: number } | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; y: number; cx: number; cy: number } | null>(null);

  // Crop window as fractions of the image (see backend media/image.py)
  const win = useMemo(() => {
    if (!dims) return null;
    if (s.fit === "fill") {
      const side = Math.min(dims.w, dims.h) / s.zoom;
      return { w: side / dims.w, h: side / dims.h };
    }
    return { w: 1 / s.zoom, h: 1 / s.zoom };
  }, [dims, s.fit, s.zoom]);

  const onDown = (e: ReactPointerEvent) => {
    (e.target as HTMLElement).setPointerCapture(e.pointerId);
    drag.current = { x: e.clientX, y: e.clientY, cx: s.crop_x, cy: s.crop_y };
  };
  const onMove = useCallback(
    (e: ReactPointerEvent) => {
      if (!drag.current || !box.current || !win) return;
      const rect = box.current.getBoundingClientRect();
      const dx = (e.clientX - drag.current.x) / rect.width;
      const dy = (e.clientY - drag.current.y) / rect.height;
      const freeX = 1 - win.w;
      const freeY = 1 - win.h;
      const nx = freeX > 0.001 ? clamp(drag.current.cx + dx / freeX) : 0.5;
      const ny = freeY > 0.001 ? clamp(drag.current.cy + dy / freeY) : 0.5;
      onChange(round(nx), round(ny));
    },
    [win, onChange],
  );

  const src = `/api/media/${media.id}/original`;
  const lockedX = win ? win.w >= 0.999 : true;
  const lockedY = win ? win.h >= 0.999 : true;

  return (
    <div className="flex justify-center rounded-lg bg-[#070707] p-3">
      <div ref={box} className="relative inline-block max-h-[360px] select-none overflow-hidden">
        <img src={src} alt="Original" draggable={false} className="block max-h-[360px] max-w-full" onLoad={(e) => setDims({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })} />
        {win && !(lockedX && lockedY) && (
          <>
            <div
              role="slider"
              aria-label="Crop position"
              aria-valuetext={`x ${Math.round(s.crop_x * 100)}%, y ${Math.round(s.crop_y * 100)}%`}
              tabIndex={0}
              onKeyDown={(e) => {
                const step = 0.02;
                if (e.key === "ArrowLeft") onChange(round(clamp(s.crop_x - step)), s.crop_y);
                if (e.key === "ArrowRight") onChange(round(clamp(s.crop_x + step)), s.crop_y);
                if (e.key === "ArrowUp") onChange(s.crop_x, round(clamp(s.crop_y - step)));
                if (e.key === "ArrowDown") onChange(s.crop_x, round(clamp(s.crop_y + step)));
              }}
              onPointerDown={onDown}
              onPointerMove={onMove}
              onPointerUp={() => (drag.current = null)}
              className="absolute cursor-move touch-none border border-white/90 shadow-[0_0_0_9999px_rgba(0,0,0,0.55)]"
              style={{
                left: `${(1 - win.w) * s.crop_x * 100}%`,
                top: `${(1 - win.h) * s.crop_y * 100}%`,
                width: `${win.w * 100}%`,
                height: `${win.h * 100}%`,
              }}
            >
              <div className="pointer-events-none absolute inset-0 grid grid-cols-3 grid-rows-3">
                {Array.from({ length: 9 }).map((_, i) => (
                  <div key={i} className="border border-white/10" />
                ))}
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

const clamp = (v: number) => Math.min(1, Math.max(0, v));
const round = (v: number) => Math.round(v * 1000) / 1000;
