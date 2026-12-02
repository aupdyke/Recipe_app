import { useEffect, useRef } from "react";
import type { FrameSet } from "../api/client";
import { LedMatrix, type LedMatrixHandle } from "./LedMatrix";

/** Plays a set of processed frames with their real timing on the LED canvas. */
export function FramePlayer({
  frames,
  playing = true,
  speed = 1,
  look = "led",
  className,
}: {
  frames: FrameSet | null;
  playing?: boolean;
  speed?: number;
  look?: "led" | "pixel";
  className?: string;
}) {
  const ref = useRef<LedMatrixHandle>(null);

  useEffect(() => {
    if (!frames || frames.frames.length === 0) {
      ref.current?.draw(null);
      return;
    }
    let i = 0;
    let timer: number | undefined;
    const tick = () => {
      ref.current?.draw(frames.frames[i]);
      if (frames.frames.length < 2 || !playing) return;
      const dur = frames.durations[i] || 100;
      i = (i + 1) % frames.frames.length;
      timer = window.setTimeout(tick, Math.max(16, dur / speed));
    };
    tick();
    return () => window.clearTimeout(timer);
  }, [frames, playing, speed]);

  return <LedMatrix ref={ref} look={look} className={className} />;
}
