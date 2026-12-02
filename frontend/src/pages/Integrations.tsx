import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, Link2, Music2, RotateCw, Unlink } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { api } from "../api/client";
import { keys, useDisplaySettings, useIntegrations, useMediaList, useUpdateDisplaySettings } from "../api/hooks";
import type { Integration, NowPlaying } from "../api/types";
import { MediaThumb } from "../components/MediaCard";
import { useToast } from "../components/Toasts";
import { Button, ErrorNote, Modal, PageHeader, Toggle } from "../components/ui";

interface ConnectResponse {
  connected: boolean;
  authorize_url: string | null;
}

export function Integrations() {
  const { data } = useIntegrations();
  const { data: settings } = useDisplaySettings();
  const updateSettings = useUpdateDisplaySettings();
  const qc = useQueryClient();
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  const [dialog, setDialog] = useState<Integration | null>(null);

  useEffect(() => {
    if (params.get("connected")) {
      toast(`${params.get("connected")} connected`);
      setParams({});
      qc.invalidateQueries({ queryKey: keys.integrations });
    }
  }, [params, setParams, toast, qc]);

  const refresh = useMutation({
    mutationFn: () => api.post("/api/integrations/refresh"),
    onSettled: () => qc.invalidateQueries({ queryKey: keys.integrations }),
  });
  const disconnect = useMutation({
    mutationFn: (p: string) => api.post(`/api/integrations/${p}/disconnect`),
    onSettled: () => qc.invalidateQueries({ queryKey: keys.integrations }),
  });

  return (
    <div>
      <PageHeader
        title="Integrations"
        subtitle="Show the artwork of whatever you're listening to. PIXELFRAME never plays audio."
        actions={
          <Button variant="ghost" icon={<RotateCw className="h-4 w-4" />} onClick={() => refresh.mutate()} loading={refresh.isPending}>
            Refresh
          </Button>
        }
      />

      <NowPlayingCard np={data?.now_playing ?? null} />

      <section className="card mt-6 flex items-center justify-between gap-4 p-5">
        <div>
          <div className="text-sm font-medium">Update album artwork automatically</div>
          <p className="mt-0.5 text-xs text-muted">In Album and Vinyl modes, follow the track that's playing. Cached artwork keeps showing when offline.</p>
        </div>
        <Toggle
          label="Automatic artwork"
          checked={!!settings?.auto_album_artwork}
          onChange={(v) => updateSettings.mutate({ auto_album_artwork: v })}
        />
      </section>

      <div className="mt-6 grid gap-4 md:grid-cols-3">
        {data?.integrations.map((i) => (
          <section key={i.provider} className="card flex flex-col p-5">
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="flex items-center gap-2 text-sm font-semibold">
                  {i.name}
                  {i.active && <span className="rounded-full bg-accent-soft px-2 py-0.5 text-[10px] font-medium uppercase tracking-wider text-accent">Active</span>}
                </div>
                <p className="mt-1 text-xs leading-relaxed text-muted">{i.description}</p>
              </div>
            </div>
            <div className="mt-4 flex-1 space-y-1 text-xs">
              <Row k="Status" v={i.connected ? `Connected${i.account_name ? ` as ${i.account_name}` : ""}` : i.configured ? "Not connected" : "Not configured"} />
              {i.last_sync && <Row k="Last sync" v={new Date(i.last_sync).toLocaleTimeString()} />}
              {i.last_error && <p className="pt-1 text-danger">{i.last_error}</p>}
              {!i.configured && i.setup_hint && <p className="break-all pt-1 text-faint">{i.setup_hint}</p>}
            </div>
            <div className="mt-4">
              {i.connected ? (
                <Button size="sm" variant="ghost" icon={<Unlink className="h-3.5 w-3.5" />} onClick={() => disconnect.mutate(i.provider)}>
                  Disconnect
                </Button>
              ) : (
                <Button size="sm" icon={<Link2 className="h-3.5 w-3.5" />} disabled={!i.configured} onClick={() => setDialog(i)}>
                  Connect
                </Button>
              )}
            </div>
          </section>
        ))}
      </div>

      <p className="mt-6 text-xs leading-relaxed text-faint">
        Spotify Development Mode apps require the app owner to have Spotify Premium and allow up to 5 listeners. If that doesn't fit, connect Last.fm: most players
        (including Spotify, Apple Music and YouTube Music) can scrobble to it.
      </p>

      {dialog && <ConnectDialog integration={dialog} redirectUri={data?.redirect_uri ?? ""} onClose={() => setDialog(null)} />}
    </div>
  );
}

function Row({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex justify-between gap-3">
      <span className="text-faint">{k}</span>
      <span className="truncate text-fg">{v}</span>
    </div>
  );
}

function NowPlayingCard({ np }: { np: NowPlaying | null }) {
  const { data: media } = useMediaList();
  const local = np?.artwork_media_id ? media?.find((m) => m.id === np.artwork_media_id) : undefined;
  return (
    <section className="card flex items-center gap-5 p-5">
      <div className="h-24 w-24 shrink-0 overflow-hidden rounded-[10px] bg-raised">
        {local ? <MediaThumb media={local} /> : np?.artwork_url ? <img src={np.artwork_url} alt="" className="h-full w-full object-cover" /> : <div className="flex h-full items-center justify-center text-faint"><Music2 className="h-6 w-6" /></div>}
      </div>
      <div className="min-w-0">
        <div className="label">{np ? (np.is_playing ? `Playing on ${np.provider}` : `Last played · ${np.provider}`) : "Nothing playing"}</div>
        <div className="mt-1 truncate text-lg font-semibold">{np?.track ?? "—"}</div>
        <div className="truncate text-sm text-muted">{[np?.artist, np?.album].filter(Boolean).join(" — ") || "Connect a service to show what you're listening to."}</div>
        {np?.progress != null && (
          <div className="mt-3 h-1 w-56 max-w-full overflow-hidden rounded-full bg-line">
            <div className="h-full bg-fg" style={{ width: `${np.progress * 100}%` }} />
          </div>
        )}
      </div>
    </section>
  );
}

function ConnectDialog({ integration, redirectUri, onClose }: { integration: Integration; redirectUri: string; onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const { data: media } = useMediaList();
  const [authUrl, setAuthUrl] = useState<string | null>(null);
  const [pasted, setPasted] = useState("");
  const [form, setForm] = useState({ username: "", track: "", artist: "", album: "", media_id: "" });
  const [error, setError] = useState<string | null>(null);

  const connect = useMutation({
    mutationFn: (body: Record<string, string | null>) => api.post<ConnectResponse>(`/api/integrations/${integration.provider}/connect`, body),
    onSuccess: (res) => {
      if (res.connected) {
        toast(`${integration.name} connected`);
        qc.invalidateQueries({ queryKey: keys.integrations });
        onClose();
      } else if (res.authorize_url) setAuthUrl(res.authorize_url);
    },
    onError: (e: Error) => setError(e.message),
  });

  const art = (media ?? []).filter((m) => m.processing_status === "ready" && m.frame_count <= 1);

  return (
    <Modal open onClose={onClose} title={`Connect ${integration.name}`} wide={integration.provider === "manual"}>
      <div className="space-y-4 text-sm">
        {error && <ErrorNote>{error}</ErrorNote>}

        {integration.provider === "spotify" && (
          <>
            {!authUrl ? (
              <>
                <p className="text-muted">You'll sign in with Spotify and grant read-only access to what's currently playing.</p>
                <Button variant="primary" onClick={() => connect.mutate({ return_to: `${window.location.origin}/integrations` })} loading={connect.isPending}>
                  Continue
                </Button>
              </>
            ) : (
              <>
                <a href={authUrl} target="_blank" rel="noreferrer" className="inline-flex items-center gap-2 rounded-lg bg-fg px-4 py-2 font-medium text-ink">
                  Open Spotify sign-in <ExternalLink className="h-4 w-4" />
                </a>
                <p className="text-xs leading-relaxed text-muted">
                  Spotify only redirects to <code className="text-fg">{redirectUri}</code>. If you're using this dashboard from another device (like a phone), that
                  page won't load after sign-in. That's expected. Copy the full address from the browser bar and paste it here:
                </p>
                <input className="input" placeholder="http://127.0.0.1:8000/api/integrations/spotify/callback?code=…" value={pasted} onChange={(e) => setPasted(e.target.value)} />
                <Button onClick={() => connect.mutate({ redirect_url: pasted })} disabled={!pasted.includes("code=")} loading={connect.isPending}>
                  Finish connecting
                </Button>
              </>
            )}
          </>
        )}

        {integration.provider === "lastfm" && (
          <>
            <p className="text-muted">Enter the Last.fm username your player scrobbles to.</p>
            <input className="input" placeholder="Username" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} />
            <Button variant="primary" onClick={() => connect.mutate({ username: form.username })} disabled={!form.username} loading={connect.isPending}>
              Connect
            </Button>
          </>
        )}

        {integration.provider === "manual" && (
          <>
            <p className="text-muted">Set what's on the turntable. This works fully offline.</p>
            <div className="grid gap-3 sm:grid-cols-3">
              <input className="input" placeholder="Track" value={form.track} onChange={(e) => setForm({ ...form, track: e.target.value })} />
              <input className="input" placeholder="Artist" value={form.artist} onChange={(e) => setForm({ ...form, artist: e.target.value })} />
              <input className="input" placeholder="Album" value={form.album} onChange={(e) => setForm({ ...form, album: e.target.value })} />
            </div>
            <div className="label">Artwork</div>
            <div className="grid max-h-56 grid-cols-5 gap-2 overflow-y-auto sm:grid-cols-8">
              {art.map((m) => (
                <button key={m.id} onClick={() => setForm({ ...form, media_id: form.media_id === m.id ? "" : m.id })} className={`rounded-[12px] p-0.5 ${form.media_id === m.id ? "ring-2 ring-fg" : ""}`} title={m.title}>
                  <MediaThumb media={m} />
                </button>
              ))}
            </div>
            <Button variant="primary" onClick={() => connect.mutate({ ...form, media_id: form.media_id || null })} loading={connect.isPending}>
              Set now playing
            </Button>
          </>
        )}
      </div>
    </Modal>
  );
}
