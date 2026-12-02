import { useMutation } from "@tanstack/react-query";
import { RotateCw } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { api } from "../api/client";
import { useDisplaySettings, usePlaybackStatus, usePlaylists, useSystemInfo, useUpdateDisplaySettings } from "../api/hooks";
import type { DisplaySettings } from "../api/types";
import { useToast } from "../components/Toasts";
import { Button, PageHeader, Segmented, Slider, StatusDot, Toggle } from "../components/ui";
import { formatBytes } from "../lib/format";

export function Settings() {
  const { data: s } = useDisplaySettings();
  const { data: playlists } = usePlaylists();
  const { data: pb } = usePlaybackStatus();
  const { data: sys } = useSystemInfo();
  const update = useUpdateDisplaySettings();
  const toast = useToast();
  const [draft, setDraft] = useState<DisplaySettings | null>(null);
  useEffect(() => {
    if (s) setDraft(s);
  }, [s]);

  const restart = useMutation({
    mutationFn: () => api.post("/api/system/restart-playback"),
    onSuccess: () => toast("Playback service restarted"),
    onError: (e: Error) => toast(e.message, "error"),
  });

  if (!draft) return null;
  const save = (patch: Partial<DisplaySettings>) => {
    setDraft({ ...draft, ...patch });
    update.mutate(patch, { onError: (e) => toast(e.message, "error") });
  };
  const hw = pb?.display;

  return (
    <div>
      <PageHeader title="Display" subtitle="Panel behaviour, startup and hardware" />
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Picture">
          <Slider label="Brightness" value={draft.brightness} min={0} max={100} format={(v) => `${v}%`} onChange={(v) => setDraft({ ...draft, brightness: v })} onCommit={(v) => save({ brightness: v })} />
          <Slider
            label="Animation speed"
            value={draft.animation_speed}
            min={0.25}
            max={3}
            step={0.05}
            format={(v) => `${v.toFixed(2)}×`}
            onChange={(v) => setDraft({ ...draft, animation_speed: v })}
            onCommit={(v) => save({ animation_speed: v })}
          />
          <Field label="Orientation">
            <Segmented
              size="sm"
              ariaLabel="Orientation"
              value={draft.rotation}
              onChange={(v) => save({ rotation: v })}
              options={[0, 90, 180, 270].map((d) => ({ value: d as 0 | 90 | 180 | 270, label: `${d}°` }))}
            />
          </Field>
        </Card>

        <Card title="Transitions">
          <Field label="Default transition">
            <Segmented
              size="sm"
              ariaLabel="Default transition"
              value={draft.transition_type}
              onChange={(v) => save({ transition_type: v })}
              options={[
                { value: "none", label: "Cut" },
                { value: "fade", label: "Fade" },
                { value: "slide", label: "Slide" },
                { value: "wipe", label: "Wipe" },
              ]}
            />
          </Field>
          <Slider
            label="Transition length"
            value={draft.transition_duration}
            min={0}
            max={3}
            step={0.1}
            format={(v) => `${v.toFixed(1)} s`}
            onChange={(v) => setDraft({ ...draft, transition_duration: v })}
            onCommit={(v) => save({ transition_duration: v })}
            disabled={draft.transition_type === "none"}
          />
        </Card>

        <Card title="Startup">
          <Field label="When the frame starts">
            <select className="input" value={draft.default_mode} onChange={(e) => save({ default_mode: e.target.value as DisplaySettings["default_mode"] })}>
              <option value="last">Resume what was playing</option>
              <option value="album">Album artwork</option>
              <option value="vinyl">Vinyl</option>
              <option value="clip">Last clip</option>
              <option value="playlist">Default playlist</option>
              <option value="off">Display off</option>
            </select>
          </Field>
          <Field label="Default playlist">
            <select className="input" value={draft.default_playlist ?? ""} onChange={(e) => save({ default_playlist: e.target.value || null })}>
              <option value="">None</option>
              {playlists?.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </Field>
        </Card>

        <Card title="Vinyl">
          <Slider label="Rotation speed" value={draft.vinyl_rpm} min={10} max={78} step={0.1} format={(v) => `${v.toFixed(1)} rpm`} onChange={(v) => setDraft({ ...draft, vinyl_rpm: v })} onCommit={(v) => save({ vinyl_rpm: v })} />
          <div className="flex gap-2">
            {[33.3, 45, 78].map((r) => (
              <Button key={r} size="sm" variant="ghost" onClick={() => save({ vinyl_rpm: r })}>
                {r}
              </Button>
            ))}
          </div>
          <Row label="Show track progress ring">
            <Toggle label="Show track progress" checked={draft.vinyl_show_progress} onChange={(v) => save({ vinyl_show_progress: v })} />
          </Row>
        </Card>

        <Card title="Hardware">
          <div className="space-y-2 text-sm">
            <StatusDot
              ok={!!hw?.hardware_connected || !hw?.hardware_mode}
              label={hw?.hardware_mode ? (hw.hardware_connected ? "64×64 HUB75 matrix connected" : "Matrix not detected (running simulator)") : "Simulator mode (development)"}
            />
            <StatusDot ok={!!hw?.renderer_alive} label={`Playback renderer ${hw?.renderer_alive ? "running" : "not running"}${hw?.renderer_restarts ? ` · recovered ${hw.renderer_restarts}×` : ""}`} />
            {hw?.hardware_error && <p className="text-xs text-danger">{hw.hardware_error}</p>}
          </div>
          <Button icon={<RotateCw className="h-4 w-4" />} onClick={() => restart.mutate()} loading={restart.isPending}>
            Restart playback service
          </Button>
        </Card>

        <Card title="System">
          {sys && (
            <dl className="grid grid-cols-2 gap-y-2 text-xs">
              <Info k="Version" v={sys.version} />
              <Info k="Device" v={sys.platform.raspberry_pi === "true" ? "Raspberry Pi" : `${sys.platform.system} ${sys.platform.machine}`} />
              <Info k="Driver" v={sys.display_driver} />
              <Info k="Video conversion" v={sys.video_processing ? "Available" : "Off (import bundles)"} />
              <Info k="Free storage" v={formatBytes(sys.disk.free)} />
              <Info k="Access password" v={sys.auth_enabled ? "On" : "Off"} />
              {sys.cpu_temp_c !== undefined && <Info k="CPU temperature" v={`${sys.cpu_temp_c.toFixed(1)} °C`} />}
            </dl>
          )}
        </Card>
      </div>
    </div>
  );
}

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="card space-y-5 p-5">
      <div className="label">{title}</div>
      {children}
    </section>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <div className="mb-2 text-xs text-muted">{label}</div>
      {children}
    </div>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-center justify-between text-sm text-muted">
      {label}
      {children}
    </div>
  );
}

function Info({ k, v }: { k: string; v: string }) {
  return (
    <>
      <dt className="text-faint">{k}</dt>
      <dd className="text-right text-fg">{v}</dd>
    </>
  );
}
