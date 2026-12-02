import { useQueryClient } from "@tanstack/react-query";
import { Upload } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";
import { uploadWithProgress } from "../api/client";
import { keys, useSystemInfo } from "../api/hooks";
import { cx } from "../lib/format";
import { useToast } from "./Toasts";

const ACCEPT = ".jpg,.jpeg,.png,.gif,.mp4,.webm,.zip";

interface Pending {
  name: string;
  progress: number;
}

/** Drag-and-drop uploader. Also accepts processed `.pixelframe.zip` bundles. */
export function UploadDropzone({ compact }: { compact?: boolean }) {
  const [drag, setDrag] = useState(false);
  const [pending, setPending] = useState<Pending[]>([]);
  const [asAlbumArt, setAsAlbumArt] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const qc = useQueryClient();
  const toast = useToast();
  const { data: sys } = useSystemInfo();

  const send = async (files: FileList | File[]) => {
    for (const file of Array.from(files)) {
      const isBundle = file.name.toLowerCase().endsWith(".zip");
      const isVideo = /\.(mp4|webm)$/i.test(file.name);
      if (isVideo && sys && !sys.video_processing) {
        toast(`${file.name}: this device can't convert video. Convert it on a computer and import the bundle.`, "error");
        continue;
      }
      if (sys && file.size > sys.max_upload_mb * 1024 * 1024) {
        toast(`${file.name} is larger than ${sys.max_upload_mb} MB`, "error");
        continue;
      }
      const form = new FormData();
      form.append("file", file);
      if (asAlbumArt && !isBundle && /\.(jpe?g|png)$/i.test(file.name)) form.append("media_type", "album_art");
      setPending((p) => [...p, { name: file.name, progress: 0 }]);
      try {
        await uploadWithProgress(
          form,
          (f) => setPending((p) => p.map((x) => (x.name === file.name ? { ...x, progress: f } : x))),
          isBundle ? "/api/media/import" : "/api/media/upload",
        );
        qc.invalidateQueries({ queryKey: keys.media });
      } catch (e) {
        toast(`${file.name}: ${(e as Error).message}`, "error");
      } finally {
        setPending((p) => p.filter((x) => x.name !== file.name));
      }
    }
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDrag(false);
    if (e.dataTransfer.files.length) send(e.dataTransfer.files);
  };

  return (
    <div>
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDrag(true);
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={onDrop}
        onClick={() => input.current?.click()}
        role="button"
        tabIndex={0}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current?.click()}
        aria-label="Upload media"
        className={cx(
          "flex cursor-pointer items-center justify-center gap-3 rounded-[var(--radius-card)] border border-dashed transition",
          compact ? "px-4 py-4" : "flex-col px-6 py-10",
          drag ? "border-fg bg-raised" : "border-line-strong hover:border-muted hover:bg-panel",
        )}
      >
        <Upload className={cx("text-muted", compact ? "h-4 w-4" : "h-6 w-6")} />
        <div className={cx("text-sm", !compact && "text-center")}>
          <span className="font-medium">Drop files</span>
          <span className="text-muted"> or click to upload</span>
          {!compact && (
            <p className="mt-1 text-xs text-faint">
              JPG, PNG, GIF{sys?.video_processing === false ? "" : ", MP4, WebM"} · processed bundles (.zip) · up to {sys?.max_upload_mb ?? "…"} MB
            </p>
          )}
        </div>
        <input
          ref={input}
          type="file"
          multiple
          accept={ACCEPT}
          className="hidden"
          onChange={(e) => {
            if (e.target.files) send(e.target.files);
            e.target.value = "";
          }}
        />
      </div>
      <label className="mt-2 flex items-center gap-2 text-xs text-muted">
        <input type="checkbox" checked={asAlbumArt} onChange={(e) => setAsAlbumArt(e.target.checked)} className="accent-[var(--color-accent)]" />
        Mark still images as album artwork
      </label>
      {pending.length > 0 && (
        <ul className="mt-3 space-y-2">
          {pending.map((p) => (
            <li key={p.name} className="flex items-center gap-3 text-xs text-muted">
              <span className="w-40 truncate">{p.name}</span>
              <div className="h-1 flex-1 overflow-hidden rounded-full bg-line">
                <div className="h-full bg-fg transition-all" style={{ width: `${p.progress * 100}%` }} />
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
