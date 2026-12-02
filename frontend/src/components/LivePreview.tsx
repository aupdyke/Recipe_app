import { useEffect, useRef, useState } from "react";
import { wsUrl } from "../lib/events";
import { FRAME_BYTES, LedMatrix, type LedMatrixHandle } from "./LedMatrix";

/** Live mirror of what the physical (or simulated) matrix is showing right now. */
export function LivePreview({ brightness = 100, className }: { brightness?: number; className?: string }) {
  const ref = useRef<LedMatrixHandle>(null);
  const [live, setLive] = useState(false);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: number | undefined;
    let closed = false;
    const connect = () => {
      ws = new WebSocket(wsUrl("/ws/display"));
      ws.binaryType = "arraybuffer";
      ws.onopen = () => setLive(true);
      ws.onmessage = (e) => {
        if (e.data instanceof ArrayBuffer && e.data.byteLength === FRAME_BYTES) ref.current?.draw(new Uint8Array(e.data));
      };
      ws.onclose = () => {
        setLive(false);
        if (!closed) timer = window.setTimeout(connect, 2000);
      };
    };
    connect();
    return () => {
      closed = true;
      window.clearTimeout(timer);
      ws?.close();
    };
  }, []);

  return (
    <div className="relative">
      <LedMatrix ref={ref} brightness={brightness} className={className} label="Live display mirror" />
      <span
        className={`absolute right-3 top-3 flex items-center gap-1.5 rounded-full bg-black/60 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wider backdrop-blur ${live ? "text-fg" : "text-faint"}`}
      >
        <span className={`h-1.5 w-1.5 rounded-full ${live ? "bg-ok" : "bg-faint"}`} />
        {live ? "Live" : "Offline"}
      </span>
    </div>
  );
}
