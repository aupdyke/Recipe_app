import { Download, LayoutGrid, Play, Search, SlidersHorizontal, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router";
import { useDeleteMedia, useMediaList, usePlaybackStatus, useSelectMedia, useUpdateMedia } from "../api/hooks";
import type { Media, MediaType } from "../api/types";
import { MediaCard, MediaThumb } from "../components/MediaCard";
import { useToast } from "../components/Toasts";
import { UploadDropzone } from "../components/UploadDropzone";
import { Button, EmptyState, IconButton, Modal, PageHeader, Segmented, Spinner } from "../components/ui";
import { formatBytes, formatDuration, MEDIA_TYPE_LABEL } from "../lib/format";

type Filter = "all" | MediaType;

export function Library() {
  const { data: media, isLoading } = useMediaList();
  const { data: pb } = usePlaybackStatus();
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const [view, setView] = useState<"led" | "original">("led");
  const [details, setDetails] = useState<Media | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<Media | null>(null);
  const select = useSelectMedia();
  const del = useDeleteMedia();
  const toast = useToast();
  const navigate = useNavigate();

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (media ?? []).filter(
      (m) =>
        (filter === "all" || m.media_type === filter) &&
        (!q ||
          m.title.toLowerCase().includes(q) ||
          m.original_filename.toLowerCase().includes(q) ||
          String(m.metadata.artist ?? "").toLowerCase().includes(q) ||
          String(m.metadata.album ?? "").toLowerCase().includes(q)),
    );
  }, [media, filter, query]);

  const counts = useMemo(() => {
    const c: Record<string, number> = { all: media?.length ?? 0 };
    media?.forEach((m) => (c[m.media_type] = (c[m.media_type] ?? 0) + 1));
    return c;
  }, [media]);

  const display = (m: Media) =>
    select.mutate(m.id, {
      onSuccess: () => toast(`Showing “${m.title}”`),
      onError: (e) => toast(e.message, "error"),
    });

  return (
    <div>
      <PageHeader title="Library" subtitle={`${counts.all} item${counts.all === 1 ? "" : "s"}`} />
      <UploadDropzone />

      <div className="mt-6 flex flex-col gap-3 lg:flex-row lg:items-center">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-faint" />
          <input className="input pl-9" placeholder="Search title, artist, album…" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search media" />
        </div>
        <div className="flex gap-3"><div className="min-w-0 flex-1 lg:w-[440px] lg:flex-none">
          <Segmented
            size="sm"
            ariaLabel="Filter by type"
            value={filter}
            onChange={setFilter}
            options={[
              { value: "all", label: "All" },
              { value: "album_art", label: "Album art" },
              { value: "image", label: "Images" },
              { value: "animation", label: "Animations" },
              { value: "video", label: "Videos" },
            ]}
          />
        </div>
        <div className="w-36 shrink-0">
          <Segmented
            size="sm"
            ariaLabel="Thumbnail style"
            value={view}
            onChange={setView}
            options={[
              { value: "led", label: "LED", icon: <LayoutGrid className="h-3 w-3" /> },
              { value: "original", label: "Source" },
            ]}
          />
        </div>
        </div>
      </div>

      <div className="mt-6">
        {isLoading ? (
          <div className="flex justify-center py-20">
            <Spinner />
          </div>
        ) : shown.length === 0 ? (
          <EmptyState
            icon={<LayoutGrid className="h-6 w-6" />}
            title={media?.length ? "No matches" : "Your library is empty"}
            body={media?.length ? "Try a different search or filter." : "Upload album covers, GIFs or short clips to get started."}
          />
        ) : (
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
            {shown.map((m) => (
              <MediaCard
                key={m.id}
                media={m}
                view={view}
                playing={pb?.media_id === m.id && pb.status === "playing"}
                onClick={() => setDetails(m)}
                actions={
                  m.processing_status === "ready" && (
                    <IconButton label={`Display ${m.title}`} className="h-8 w-8 bg-black/70 text-fg backdrop-blur hover:bg-black" onClick={() => display(m)}>
                      <Play className="h-3.5 w-3.5" />
                    </IconButton>
                  )
                }
              />
            ))}
          </div>
        )}
      </div>

      {details && (
        <MediaDetails
          media={media?.find((m) => m.id === details.id) ?? details}
          onClose={() => setDetails(null)}
          onDisplay={display}
          onEdit={(m) => navigate(`/library/${m.id}/edit`)}
          onDelete={(m) => setConfirmDelete(m)}
        />
      )}

      <Modal
        open={!!confirmDelete}
        onClose={() => setConfirmDelete(null)}
        title="Delete media?"
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirmDelete(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={del.isPending}
              icon={<Trash2 className="h-4 w-4" />}
              onClick={() =>
                confirmDelete &&
                del.mutate(confirmDelete.id, {
                  onSuccess: () => {
                    setConfirmDelete(null);
                    setDetails(null);
                  },
                  onError: (e) => toast(e.message, "error"),
                })
              }
            >
              Delete
            </Button>
          </>
        }
      >
        <p className="text-sm text-muted">
          “{confirmDelete?.title}” will be removed from the library and from every playlist. This cannot be undone.
        </p>
      </Modal>
    </div>
  );
}

function MediaDetails({
  media,
  onClose,
  onDisplay,
  onEdit,
  onDelete,
}: {
  media: Media;
  onClose: () => void;
  onDisplay: (m: Media) => void;
  onEdit: (m: Media) => void;
  onDelete: (m: Media) => void;
}) {
  const update = useUpdateMedia();
  const toast = useToast();
  const [title, setTitle] = useState(media.title);
  const [artist, setArtist] = useState(String(media.metadata.artist ?? ""));
  const [album, setAlbum] = useState(String(media.metadata.album ?? ""));
  const [type, setType] = useState<MediaType>(media.media_type);
  const [loop, setLoop] = useState(media.loop);
  const still = media.frame_count <= 1;

  const save = () =>
    update.mutate(
      { id: media.id, title: title.trim() || media.title, artist, album, media_type: type, loop },
      { onSuccess: () => toast("Saved"), onError: (e) => toast(e.message, "error") },
    );

  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={media.title}
      footer={
        <>
          <Button variant="danger" size="sm" icon={<Trash2 className="h-3.5 w-3.5" />} onClick={() => onDelete(media)} className="mr-auto">
            Delete
          </Button>
          <Button size="sm" variant="ghost" onClick={save} loading={update.isPending}>
            Save
          </Button>
          <Button size="sm" icon={<SlidersHorizontal className="h-3.5 w-3.5" />} onClick={() => onEdit(media)} disabled={media.processing_status !== "ready"}>
            Edit
          </Button>
          <Button size="sm" variant="primary" icon={<Play className="h-3.5 w-3.5" />} onClick={() => onDisplay(media)} disabled={media.processing_status !== "ready"}>
            Display
          </Button>
        </>
      }
    >
      <div className="grid gap-5 sm:grid-cols-[200px_1fr]">
        <MediaThumb media={media} />
        <div className="space-y-3">
          <Field label="Title">
            <input className="input" value={title} onChange={(e) => setTitle(e.target.value)} />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Artist">
              <input className="input" value={artist} onChange={(e) => setArtist(e.target.value)} />
            </Field>
            <Field label="Album">
              <input className="input" value={album} onChange={(e) => setAlbum(e.target.value)} />
            </Field>
          </div>
          <Field label="Type">
            <select className="input" value={type} onChange={(e) => setType(e.target.value as MediaType)}>
              {(Object.keys(MEDIA_TYPE_LABEL) as MediaType[])
                .filter((t) => (still ? t === "album_art" || t === "image" : t !== "album_art"))
                .map((t) => (
                  <option key={t} value={t}>
                    {MEDIA_TYPE_LABEL[t]}
                  </option>
                ))}
            </select>
          </Field>
          {!still && (
            <label className="flex items-center gap-2 text-sm text-muted">
              <input type="checkbox" checked={loop} onChange={(e) => setLoop(e.target.checked)} className="accent-[var(--color-accent)]" />
              Loop when shown on its own
            </label>
          )}
        </div>
      </div>
      <dl className="mt-5 grid grid-cols-2 gap-x-6 gap-y-2 border-t border-line pt-4 text-xs sm:grid-cols-4">
        <Meta k="Frames" v={String(media.frame_count)} />
        <Meta k="Frame rate" v={media.fps ? `${media.fps.toFixed(1)} fps` : "—"} />
        <Meta k="Duration" v={formatDuration(media.duration)} />
        <Meta k="Source" v={`${media.source_format.toUpperCase()}${media.metadata.size_bytes ? ` · ${formatBytes(media.metadata.size_bytes)}` : ""}`} />
        <Meta k="File" v={media.original_filename} />
        <Meta k="Status" v={media.processing_status} />
        {media.processing_status === "ready" && (
          <a href={`/api/media/${media.id}/export`} className="col-span-2 flex items-center gap-1.5 text-muted hover:text-fg">
            <Download className="h-3.5 w-3.5" /> Download processed bundle
          </a>
        )}
      </dl>
      {media.processing_error && <p className="mt-3 text-xs text-danger">{media.processing_error}</p>}
    </Modal>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="label mb-1.5 block">{label}</span>
      {children}
    </label>
  );
}

function Meta({ k, v }: { k: string; v: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-faint">{k}</dt>
      <dd className="truncate text-fg">{v}</dd>
    </div>
  );
}
