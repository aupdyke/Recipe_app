import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LedMatrix } from "../components/LedMatrix";
import { Segmented, Slider } from "../components/ui";
import { formatDuration } from "../lib/format";
import { Dashboard } from "../pages/Dashboard";
import { Library } from "../pages/Library";
import { Playlists } from "../pages/Playlists";
import { media, mockFetch, playback, playlist, renderWithProviders } from "./utils";

afterEach(() => {
  vi.unstubAllGlobals();
});

const displaySettings = {
  brightness: 60,
  default_mode: "last",
  animation_speed: 1,
  default_playlist: null,
  transition_type: "fade",
  transition_duration: 0.6,
  rotation: 0,
  vinyl_rpm: 33.3,
  vinyl_show_progress: true,
  auto_album_artwork: true,
  album_media_id: null,
  vinyl_label_media_id: null,
};

describe("primitives", () => {
  it("LedMatrix renders an accessible canvas", () => {
    render(<LedMatrix frame={new Uint8Array(64 * 64 * 3)} label="Preview" />);
    const canvas = screen.getByRole("img", { name: "Preview" });
    expect(canvas.tagName).toBe("CANVAS");
  });

  it("Slider reports changes and shows formatted value", () => {
    const onChange = vi.fn();
    render(<Slider label="Brightness" value={40} min={0} max={100} onChange={onChange} format={(v) => `${v}%`} />);
    expect(screen.getByText("40%")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Brightness"), { target: { value: "75" } });
    expect(onChange).toHaveBeenCalledWith(75);
  });

  it("Segmented marks the active option", () => {
    const onChange = vi.fn();
    render(<Segmented ariaLabel="Fit" value="fill" onChange={onChange} options={[{ value: "fill", label: "Fill" }, { value: "fit", label: "Fit" }]} />);
    expect(screen.getByRole("radio", { name: "Fill" })).toHaveAttribute("aria-checked", "true");
    fireEvent.click(screen.getByRole("radio", { name: "Fit" }));
    expect(onChange).toHaveBeenCalledWith("fit");
  });

  it("formats durations", () => {
    expect(formatDuration(0)).toBe("—");
    expect(formatDuration(4.25)).toBe("4.3s");
    expect(formatDuration(75)).toBe("1:15");
  });
});

describe("Library", () => {
  const items = [
    media({ id: "a", title: "Sunset Grid", media_type: "album_art" }),
    media({ id: "b", title: "Plasma", media_type: "animation", frame_count: 48, duration: 2.9, source_format: "gif" }),
    media({ id: "c", title: "Ocean Drift", media_type: "video", frame_count: 36, duration: 3, source_format: "mp4" }),
  ];

  it("lists, filters and searches media", async () => {
    mockFetch({
      "/api/media": items,
      "/api/playback/status": playback(),
      "/api/system/info": { max_upload_mb: 200, video_processing: true },
    });
    renderWithProviders(<Library />);
    expect(await screen.findByText("Plasma")).toBeInTheDocument();
    expect(screen.getByText("Ocean Drift")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("radio", { name: "Animations" }));
    expect(screen.queryByText("Ocean Drift")).not.toBeInTheDocument();
    expect(screen.getByText("Plasma")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("radio", { name: "All" }));
    fireEvent.change(screen.getByLabelText("Search media"), { target: { value: "ocean" } });
    expect(screen.getByText("Ocean Drift")).toBeInTheDocument();
    expect(screen.queryByText("Plasma")).not.toBeInTheDocument();
  });

  it("sends select command when displaying an item", async () => {
    const spy = mockFetch({
      "/api/media": items,
      "/api/playback/status": playback(),
      "/api/system/info": { max_upload_mb: 200, video_processing: true },
      "POST /api/playback/select/b": { accepted: true },
    });
    renderWithProviders(<Library />);
    fireEvent.click(await screen.findByRole("button", { name: "Display Plasma" }));
    await waitFor(() =>
      expect(spy).toHaveBeenCalledWith("/api/playback/select/b", expect.objectContaining({ method: "POST", headers: expect.objectContaining({ "X-PixelFrame-Client": "web" }) })),
    );
  });

  it("asks for confirmation before deleting", async () => {
    const spy = mockFetch({
      "/api/media": items,
      "/api/playback/status": playback(),
      "/api/system/info": { max_upload_mb: 200, video_processing: true },
      "DELETE /api/media/a": {},
    });
    renderWithProviders(<Library />);
    fireEvent.click(await screen.findByRole("button", { name: "Open Sunset Grid" }));
    const details = await screen.findByRole("dialog", { name: "Sunset Grid" });
    fireEvent.click(within(details).getByRole("button", { name: "Delete" }));
    const confirm = await screen.findByRole("dialog", { name: "Delete media?" });
    expect(spy).not.toHaveBeenCalledWith("/api/media/a", expect.objectContaining({ method: "DELETE" }));
    fireEvent.click(within(confirm).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith("/api/media/a", expect.objectContaining({ method: "DELETE" })));
  });
});

describe("Dashboard", () => {
  it("shows now playing and sends transport + mode commands", async () => {
    const spy = mockFetch({
      "/api/playback/status": playback({ title: "Plasma", status: "playing" }),
      "/api/display/settings": displaySettings,
      "/api/media": [media()],
      "/api/playlists": [],
      "/api/integrations": { integrations: [], now_playing: null, redirect_uri: "" },
      "POST /api/playback/pause": { accepted: true },
      "POST /api/display/mode": { accepted: true },
    });
    renderWithProviders(<Dashboard />);
    expect(await screen.findByText("Plasma")).toBeInTheDocument();
    expect(screen.getByText("Simulator mode")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith("/api/playback/pause", expect.objectContaining({ method: "POST" })));

    fireEvent.click(screen.getByRole("button", { name: /Vinyl/ }));
    await waitFor(() =>
      expect(spy).toHaveBeenCalledWith("/api/display/mode", expect.objectContaining({ method: "POST", body: JSON.stringify({ mode: "vinyl" }) })),
    );
  });
});

describe("Playlists", () => {
  it("renders items in order with positions", async () => {
    mockFetch({
      "/api/playlists": [
        playlist({
          items: [
            { id: "i1", media_id: "a", position: 0, duration: 5, media: media({ id: "a", title: "First" }) },
            { id: "i2", media_id: "b", position: 1, duration: null, media: media({ id: "b", title: "Second" }) },
          ],
          total_duration: 15,
        }),
      ],
      "/api/playback/status": playback({ mode: "album" }),
    });
    renderWithProviders(<Playlists />);
    const first = await screen.findByText("First");
    const second = screen.getByText("Second");
    expect(first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByLabelText("Reorder item 1")).toBeInTheDocument();
    expect(screen.getByLabelText("Reorder item 2")).toBeInTheDocument();
  });

  it("removing an item sends the new order", async () => {
    const spy = mockFetch({
      "/api/playlists": [
        playlist({
          items: [
            { id: "i1", media_id: "a", position: 0, duration: 5, media: media({ id: "a", title: "First" }) },
            { id: "i2", media_id: "b", position: 1, duration: null, media: media({ id: "b", title: "Second" }) },
          ],
        }),
      ],
      "/api/playback/status": playback(),
      "PUT /api/playlists/pl_1": playlist(),
    });
    renderWithProviders(<Playlists />);
    await screen.findByText("First");
    fireEvent.click(screen.getAllByRole("button", { name: "Remove from playlist" })[0]);
    await waitFor(() => {
      const call = spy.mock.calls.find(([url, init]) => url === "/api/playlists/pl_1" && init?.method === "PUT");
      expect(call).toBeTruthy();
      expect(JSON.parse(call![1]!.body as string).items).toEqual([{ media_id: "b", duration: null }]);
    });
  });
});
