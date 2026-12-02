import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef } from "react";
import { cx } from "../lib/format";

export const MATRIX = 64;
export const FRAME_BYTES = MATRIX * MATRIX * 3;

export interface LedMatrixHandle {
  draw(frame: Uint8Array | null): void;
}

interface Props {
  /** Initial / controlled frame (raw RGB24, 12 288 bytes). */
  frame?: Uint8Array | null;
  /** 0–100, mirrors the panel's PWM brightness. */
  brightness?: number;
  /** "led" shows round diodes with gaps (realistic); "pixel" shows hard squares. */
  look?: "led" | "pixel";
  className?: string;
  label?: string;
}

/**
 * Renders a 64×64 frame the way the HUB75 panel shows it: individual
 * diodes on a black substrate. Drawing is imperative (via ref) so the live
 * mirror can push ~15 fps without React re-renders.
 */
export const LedMatrix = forwardRef<LedMatrixHandle, Props>(function LedMatrix(
  { frame = null, brightness = 100, look = "led", className, label = "LED matrix preview" },
  ref,
) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const lastFrame = useRef<Uint8Array | null>(frame);
  const sizeRef = useRef(0);

  const paint = useCallback(
    (data: Uint8Array | null) => {
      const canvas = canvasRef.current;
      if (!canvas) return;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      const size = canvas.width;
      const cell = size / MATRIX;
      ctx.fillStyle = "#050505";
      ctx.fillRect(0, 0, size, size);
      if (!data || data.length < FRAME_BYTES) {
        ctx.fillStyle = "#0e0e10";
        drawGrid(ctx, cell, look, () => "#0e0e10");
        return;
      }
      // Perceptual floor so dim settings stay visible on a monitor
      const b = brightness <= 0 ? 0 : 0.12 + 0.88 * (brightness / 100);
      drawGrid(ctx, cell, look, (i) => {
        const o = i * 3;
        const r = Math.round(data[o] * b);
        const g = Math.round(data[o + 1] * b);
        const bl = Math.round(data[o + 2] * b);
        // Unlit diodes are still faintly visible on a real panel
        return r + g + bl < 6 ? "#101012" : `rgb(${r},${g},${bl})`;
      });
    },
    [brightness, look],
  );

  useImperativeHandle(ref, () => ({
    draw(f: Uint8Array | null) {
      lastFrame.current = f;
      paint(f);
    },
  }));

  useEffect(() => {
    if (frame !== undefined) lastFrame.current = frame;
    paint(lastFrame.current);
  }, [frame, paint]);

  // Keep the backing store sharp for the element's CSS size and DPR
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const resize = () => {
      const css = canvas.getBoundingClientRect().width || 320;
      const dpr = window.devicePixelRatio || 1;
      const target = Math.max(MATRIX * 2, Math.round((css * dpr) / MATRIX) * MATRIX);
      if (target !== sizeRef.current) {
        sizeRef.current = target;
        canvas.width = canvas.height = target;
        paint(lastFrame.current);
      }
    };
    resize();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(resize);
    ro.observe(canvas);
    return () => ro.disconnect();
  }, [paint]);

  return (
    <canvas
      ref={canvasRef}
      role="img"
      aria-label={label}
      className={cx("aspect-square w-full rounded-[10px] bg-[#050505]", className)}
      width={320}
      height={320}
    />
  );
});

function drawGrid(
  ctx: CanvasRenderingContext2D,
  cell: number,
  look: "led" | "pixel",
  color: (index: number) => string,
) {
  if (look === "pixel" || cell < 3) {
    for (let y = 0; y < MATRIX; y++)
      for (let x = 0; x < MATRIX; x++) {
        ctx.fillStyle = color(y * MATRIX + x);
        ctx.fillRect(x * cell, y * cell, Math.ceil(cell), Math.ceil(cell));
      }
    return;
  }
  const r = cell * 0.38;
  for (let y = 0; y < MATRIX; y++)
    for (let x = 0; x < MATRIX; x++) {
      ctx.fillStyle = color(y * MATRIX + x);
      ctx.beginPath();
      ctx.arc(x * cell + cell / 2, y * cell + cell / 2, r, 0, Math.PI * 2);
      ctx.fill();
    }
}
