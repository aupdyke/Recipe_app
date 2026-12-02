/** Thin fetch wrapper. Adds the CSRF header the backend requires on mutations. */

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

const CLIENT_HEADER = { "X-PixelFrame-Client": "web" };

async function parseError(res: Response): Promise<ApiError> {
  let message = `${res.status} ${res.statusText}`;
  try {
    const body = await res.json();
    if (typeof body.detail === "string") message = body.detail;
    else if (Array.isArray(body.detail))
      message = body.detail.map((d: { msg?: string; loc?: unknown[] }) => `${(d.loc ?? []).slice(1).join(".")}: ${d.msg}`).join("; ");
  } catch {
    /* non-JSON error */
  }
  if (res.status === 401) window.dispatchEvent(new Event("pixelframe:unauthorized"));
  return new ApiError(res.status, message);
}

export async function request<T>(method: string, path: string, body?: unknown, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { ...CLIENT_HEADER, ...(init.headers as Record<string, string>) };
  let payload: BodyInit | undefined;
  if (body instanceof FormData) payload = body;
  else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  const res = await fetch(path, { ...init, method, headers, body: payload, credentials: "same-origin" });
  if (!res.ok) throw await parseError(res);
  if (res.status === 204) return undefined as T;
  const type = res.headers.get("content-type") ?? "";
  return (type.includes("application/json") ? res.json() : res.text()) as Promise<T>;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body),
  put: <T>(path: string, body?: unknown) => request<T>("PUT", path, body),
  del: <T>(path: string) => request<T>("DELETE", path),
};

export interface FrameSet {
  frames: Uint8Array[];
  durations: number[];
}

/** Fetch the processed raw RGB frames of a media item. */
export async function fetchFrames(mediaId: string, version = ""): Promise<FrameSet> {
  const res = await fetch(`/api/media/${mediaId}/preview?format=raw&v=${version}`, { credentials: "same-origin" });
  if (!res.ok) throw await parseError(res);
  const buf = new Uint8Array(await res.arrayBuffer());
  const count = Number(res.headers.get("X-Frame-Count") ?? 1);
  const fps = Number(res.headers.get("X-Fps") ?? 0);
  const durHeader = res.headers.get("X-Frame-Durations");
  const frames: Uint8Array[] = [];
  const size = 64 * 64 * 3;
  for (let i = 0; i < count; i++) frames.push(buf.subarray(i * size, (i + 1) * size));
  const durations = durHeader
    ? durHeader.split(",").map(Number)
    : frames.map(() => (fps > 0 ? 1000 / fps : 0));
  return { frames, durations };
}

/** Render unsaved editor settings; the server returns a vertical PNG strip. */
export async function fetchLivePreview(mediaId: string, settings: unknown, signal?: AbortSignal): Promise<FrameSet> {
  const res = await fetch(`/api/media/${mediaId}/preview?max_frames=36`, {
    method: "POST",
    headers: { ...CLIENT_HEADER, "Content-Type": "application/json" },
    body: JSON.stringify(settings),
    signal,
    credentials: "same-origin",
  });
  if (!res.ok) throw await parseError(res);
  const count = Number(res.headers.get("X-Frame-Count") ?? 1);
  const durations = (res.headers.get("X-Frame-Durations") ?? "0").split(",").map(Number);
  const bitmap = await createImageBitmap(await res.blob());
  const canvas = document.createElement("canvas");
  canvas.width = 64;
  canvas.height = 64 * count;
  const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
  ctx.drawImage(bitmap, 0, 0);
  const frames: Uint8Array[] = [];
  for (let i = 0; i < count; i++) {
    const rgba = ctx.getImageData(0, i * 64, 64, 64).data;
    const rgb = new Uint8Array(64 * 64 * 3);
    for (let p = 0, q = 0; p < rgba.length; p += 4, q += 3) {
      rgb[q] = rgba[p];
      rgb[q + 1] = rgba[p + 1];
      rgb[q + 2] = rgba[p + 2];
    }
    frames.push(rgb);
  }
  return { frames, durations };
}

export function uploadWithProgress(
  form: FormData,
  onProgress: (fraction: number) => void,
  path = "/api/media/upload",
): Promise<unknown> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", path);
    xhr.setRequestHeader("X-PixelFrame-Client", "web");
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      let body: { detail?: string } = {};
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        /* ignore */
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body);
      else reject(new ApiError(xhr.status, body.detail ?? `Upload failed (${xhr.status})`));
    };
    xhr.onerror = () => reject(new ApiError(0, "Network error during upload"));
    xhr.send(form);
  });
}
