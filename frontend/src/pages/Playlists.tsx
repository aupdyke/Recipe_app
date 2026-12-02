import {
  closestCenter,
  DndContext,
  KeyboardSensor,
  PointerSensor,
  TouchSensor,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import { arrayMove, SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { GripVertical, ListMusic, Play, Plus, Square, Trash2, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router";
import {
  useCreatePlaylist,
  useDeletePlaylist,
  useMediaList,
  usePlaybackCommand,
  usePlaybackStatus,
  usePlaylists,
  usePlayPlaylist,
  useUpdatePlaylist,
} from "../api/hooks";
import type { Media, Playlist, PlaylistItem, TransitionType } from "../api/types";
import { MediaThumb } from "../components/MediaCard";
import { useToast } from "../components/Toasts";
import { Button, EmptyState, IconButton, Modal, PageHeader, Segmented, Toggle } from "../components/ui";
import { cx, formatDuration, MEDIA_TYPE_LABEL } from "../lib/format";

export function Playlists() {
  const { data: playlists } = usePlaylists();
  const [params, setParams] = useSearchParams();
  const create = useCreatePlaylist();
  const toast = useToast();
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState("");
  const selectedId = params.get("id") ?? playlists?.[0]?.id;
  const selected = playlists?.find((p) => p.id === selectedId);
  const { data: pb } = usePlaybackStatus();

  const submit = () => {
    if (!name.trim()) return;
    create.mutate(
      { name: name.trim() },
      {
        onSuccess: (p) => {
          setNaming(false);
          setName("");
          setParams({ id: p.id });
        },
        onError: (e) => toast(e.message, "error"),
      },
    );
  };

  return (
    <div>
      <PageHeader
        title="Playlists"
        subtitle="Sequences of artwork and clips with timing and transitions"
        actions={
          <Button variant="primary" icon={<Plus className="h-4 w-4" />} onClick={() => setNaming(true)}>
            New playlist
          </Button>
        }
      />
      {playlists && playlists.length === 0 ? (
        <EmptyState
          icon={<ListMusic className="h-6 w-6" />}
          title="No playlists yet"
          body="Group album covers and clips into a rotation for the frame."
          action={<Button onClick={() => setNaming(true)}>Create playlist</Button>}
        />
      ) : (
        <div className="grid gap-6 md:grid-cols-[240px_minmax(0,1fr)]">
          <nav className="flex gap-2 overflow-x-auto md:flex-col md:overflow-visible" aria-label="Playlists">
            {playlists?.map((p) => (
              <button
                key={p.id}
                onClick={() => setParams({ id: p.id })}
                className={cx(
                  "flex shrink-0 items-center justify-between gap-3 rounded-lg border px-3 py-2.5 text-left text-sm transition",
                  p.id === selectedId ? "border-line-strong bg-raised" : "border-transparent text-muted hover:bg-panel hover:text-fg",
                )}
              >
                <span className="flex items-center gap-2 truncate">
                  {pb?.playlist_id === p.id && pb.status === "playing" && <span className="h-1.5 w-1.5 rounded-full bg-accent" />}
                  {p.name}
                </span>
                <span className="text-xs text-faint">{p.items.length}</span>
              </button>
            ))}
          </nav>
          {selected && <PlaylistEditor key={selected.id} playlist={selected} />}
        </div>
      )}

      <Modal
        open={naming}
        onClose={() => setNaming(false)}
        title="New playlist"
        footer={
          <>
            <Button variant="ghost" onClick={() => setNaming(false)}>
              Cancel
            </Button>
            <Button variant="primary" onClick={submit} loading={create.isPending} disabled={!name.trim()}>
              Create
            </Button>
          </>
        }
      >
        <input autoFocus className="input" placeholder="Playlist name" value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && submit()} aria-label="Playlist name" />
      </Modal>
    </div>
  );
}

type DraftItem = { key: string; media_id: string; duration: number | null; media: Media | null };

function PlaylistEditor({ playlist }: { playlist: Playlist }) {
  const update = useUpdatePlaylist();
  const del = useDeletePlaylist();
  const play = usePlayPlaylist();
  const command = usePlaybackCommand();
  const { data: pb } = usePlaybackStatus();
  const toast = useToast();
  const [picking, setPicking] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [name, setName] = useState(playlist.name);
  const isPlaying = pb?.playlist_id === playlist.id && pb.status === "playing" && pb.mode === "playlist";

  const items: DraftItem[] = useMemo(
    () => playlist.items.map((i: PlaylistItem) => ({ key: i.id, media_id: i.media_id, duration: i.duration, media: i.media })),
    [playlist.items],
  );

  useEffect(() => setName(playlist.name), [playlist.name]);

  const save = (next: { media_id: string; duration: number | null }[]) =>
    update.mutate({ id: playlist.id, items: next.map(({ media_id, duration }) => ({ media_id, duration })) }, { onError: (e) => toast(e.message, "error") });
  const setField = (body: Partial<Playlist>) =>
    update.mutate({ id: playlist.id, ...body } as never, { onError: (e) => toast(e.message, "error") });

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 150, tolerance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  const onDragEnd = (e: DragEndEvent) => {
    if (!e.over || e.active.id === e.over.id) return;
    const from = items.findIndex((i) => i.key === e.active.id);
    const to = items.findIndex((i) => i.key === e.over!.id);
    save(arrayMove(items, from, to));
  };

  return (
    <section className="card p-4 sm:p-5">
      <div className="flex flex-wrap items-center gap-3">
        <input
          className="min-w-0 flex-1 bg-transparent text-lg font-semibold outline-none"
          value={name}
          aria-label="Playlist name"
          onChange={(e) => setName(e.target.value)}
          onBlur={() => name.trim() && name !== playlist.name && setField({ name: name.trim() })}
        />
        <span className="text-xs text-muted">
          {playlist.items.length} items · {formatDuration(playlist.total_duration)}
        </span>
        {isPlaying ? (
          <Button icon={<Square className="h-3.5 w-3.5" />} onClick={() => command.mutate("stop")}>
            Stop
          </Button>
        ) : (
          <Button
            variant="primary"
            icon={<Play className="h-4 w-4" />}
            disabled={!playlist.items.length}
            onClick={() => play.mutate({ id: playlist.id }, { onSuccess: () => toast(`Playing “${playlist.name}”`), onError: (e) => toast(e.message, "error") })}
          >
            Play
          </Button>
        )}
      </div>

      <div className="mt-5 grid gap-4 border-y border-line py-4 sm:grid-cols-4">
        <label className="flex items-center justify-between gap-3 text-sm text-muted sm:flex-col sm:items-start">
          Loop playlist
          <Toggle label="Loop playlist" checked={playlist.loop} onChange={(v) => setField({ loop: v })} />
        </label>
        <label className="flex items-center justify-between gap-3 text-sm text-muted sm:flex-col sm:items-start">
          Shuffle
          <Toggle label="Shuffle" checked={playlist.shuffle} onChange={(v) => setField({ shuffle: v })} />
        </label>
        <label className="block text-sm text-muted">
          Image duration
          <div className="mt-1.5 flex items-center gap-2">
            <input
              type="number"
              min={1}
              max={3600}
              className="input w-24"
              defaultValue={playlist.default_item_duration}
              onBlur={(e) => {
                const v = Number(e.target.value);
                if (v > 0 && v !== playlist.default_item_duration) setField({ default_item_duration: v });
              }}
            />
            <span className="text-xs">sec</span>
          </div>
        </label>
        <div className="text-sm text-muted">
          Transition
          <div className="mt-1.5">
            <select
              className="input"
              value={playlist.transition_type ?? "default"}
              onChange={(e) => setField({ transition_type: e.target.value === "default" ? null : (e.target.value as TransitionType) })}
            >
              <option value="default">Display default</option>
              <option value="none">Cut</option>
              <option value="fade">Fade</option>
              <option value="slide">Slide</option>
              <option value="wipe">Wipe</option>
            </select>
          </div>
        </div>
      </div>

      {items.length === 0 ? (
        <div className="py-10 text-center text-sm text-muted">This playlist is empty.</div>
      ) : (
        <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
          <SortableContext items={items.map((i) => i.key)} strategy={verticalListSortingStrategy}>
            <ol className="mt-3 space-y-1.5">
              {items.map((item, idx) => (
                <SortableRow
                  key={item.key}
                  item={item}
                  index={idx}
                  current={isPlaying && (playlist.shuffle ? pb?.media_id === item.media_id : pb?.index === idx)}
                  defaultDuration={playlist.default_item_duration}
                  onDuration={(d) => save(items.map((i) => (i.key === item.key ? { ...i, duration: d } : i)))}
                  onRemove={() => save(items.filter((i) => i.key !== item.key))}
                  onPlayFrom={() => play.mutate({ id: playlist.id, start_index: idx })}
                />
              ))}
            </ol>
          </SortableContext>
        </DndContext>
      )}

      <div className="mt-4 flex justify-between">
        <Button variant="ghost" size="sm" icon={<Trash2 className="h-3.5 w-3.5" />} onClick={() => setConfirm(true)}>
          Delete playlist
        </Button>
        <Button size="sm" icon={<Plus className="h-3.5 w-3.5" />} onClick={() => setPicking(true)}>
          Add media
        </Button>
      </div>

      {picking && (
        <MediaPicker
          onClose={() => setPicking(false)}
          onAdd={(ids) => {
            save([...items, ...ids.map((id) => ({ key: id, media_id: id, duration: null, media: null }))]);
            setPicking(false);
          }}
        />
      )}
      <Modal
        open={confirm}
        onClose={() => setConfirm(false)}
        title="Delete playlist?"
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirm(false)}>
              Cancel
            </Button>
            <Button variant="danger" loading={del.isPending} onClick={() => del.mutate(playlist.id, { onSuccess: () => setConfirm(false) })}>
              Delete
            </Button>
          </>
        }
      >
        <p className="text-sm text-muted">“{playlist.name}” will be deleted. Your media stays in the library.</p>
      </Modal>
    </section>
  );
}

function SortableRow({
  item,
  index,
  current,
  defaultDuration,
  onDuration,
  onRemove,
  onPlayFrom,
}: {
  item: DraftItem;
  index: number;
  current: boolean;
  defaultDuration: number;
  onDuration: (d: number | null) => void;
  onRemove: () => void;
  onPlayFrom: () => void;
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: item.key });
  const m = item.media;
  const animated = (m?.frame_count ?? 1) > 1;
  return (
    <li
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={cx(
        "flex items-center gap-3 rounded-xl border bg-panel px-2 py-2",
        isDragging ? "z-10 border-line-strong shadow-2xl" : current ? "border-fg/40" : "border-line",
      )}
    >
      <button className="cursor-grab touch-none p-1 text-faint hover:text-fg active:cursor-grabbing" aria-label={`Reorder item ${index + 1}`} {...attributes} {...listeners}>
        <GripVertical className="h-4 w-4" />
      </button>
      <span className="w-5 text-right text-xs tabular-nums text-faint">{index + 1}</span>
      <button className="w-11 shrink-0" onClick={onPlayFrom} aria-label="Play from here">
        {m ? <MediaThumb media={m} /> : <div className="aspect-square rounded-[10px] bg-raised" />}
      </button>
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm">{m?.title ?? "…"}</div>
        <div className="text-xs text-muted">
          {m ? MEDIA_TYPE_LABEL[m.media_type] : ""}
          {animated && m ? ` · ${formatDuration(m.duration)} loop` : ""}
        </div>
      </div>
      <label className="flex items-center gap-1.5 text-xs text-muted">
        <input
          type="number"
          min={1}
          max={3600}
          placeholder={animated ? "1×" : String(defaultDuration)}
          defaultValue={item.duration ?? ""}
          aria-label="Duration in seconds"
          className="input h-8 w-16 px-2 py-1 text-xs"
          onBlur={(e) => {
            const v = e.target.value === "" ? null : Number(e.target.value);
            if (v !== item.duration && (v === null || v > 0)) onDuration(v);
          }}
        />
        s
      </label>
      <IconButton label="Remove from playlist" className="h-8 w-8" onClick={onRemove}>
        <X className="h-4 w-4" />
      </IconButton>
    </li>
  );
}

function MediaPicker({ onClose, onAdd }: { onClose: () => void; onAdd: (ids: string[]) => void }) {
  const { data: media } = useMediaList();
  const [chosen, setChosen] = useState<string[]>([]);
  const [filter, setFilter] = useState<"all" | "still" | "motion">("all");
  const ready = (media ?? []).filter(
    (m) => m.processing_status === "ready" && (filter === "all" || (filter === "still" ? m.frame_count <= 1 : m.frame_count > 1)),
  );
  const toggle = (id: string) => setChosen((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id]));
  return (
    <Modal
      open
      wide
      onClose={onClose}
      title="Add media"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" disabled={!chosen.length} onClick={() => onAdd(chosen)}>
            Add {chosen.length || ""}
          </Button>
        </>
      }
    >
      <div className="mb-4 w-64">
        <Segmented size="sm" value={filter} onChange={setFilter} options={[{ value: "all", label: "All" }, { value: "still", label: "Stills" }, { value: "motion", label: "Motion" }]} />
      </div>
      <div className="grid grid-cols-3 gap-2 sm:grid-cols-5">
        {ready.map((m) => {
          const n = chosen.indexOf(m.id);
          return (
            <button key={m.id} onClick={() => toggle(m.id)} className={cx("relative rounded-[12px] p-0.5", n >= 0 ? "ring-2 ring-fg" : "hover:ring-1 hover:ring-line-strong")} aria-pressed={n >= 0} title={m.title}>
              <MediaThumb media={m} />
              {n >= 0 && <span className="absolute right-1.5 top-1.5 flex h-5 w-5 items-center justify-center rounded-full bg-fg text-[11px] font-semibold text-ink">{n + 1}</span>}
            </button>
          );
        })}
      </div>
    </Modal>
  );
}

// Unused-variable guard for Segmented generic inference in strict builds
export type { DraftItem };
