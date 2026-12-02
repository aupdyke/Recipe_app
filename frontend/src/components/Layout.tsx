import { Disc3, LayoutGrid, ListMusic, LogOut, Plug, Radio, Settings2 } from "lucide-react";
import { NavLink, Outlet } from "react-router";
import { useAuthStatus, usePlaybackStatus } from "../api/hooks";
import { api } from "../api/client";
import { useEvents } from "../lib/events";
import { cx } from "../lib/format";

const NAV = [
  { to: "/", label: "Now Playing", icon: Radio, end: true },
  { to: "/library", label: "Library", icon: LayoutGrid },
  { to: "/playlists", label: "Playlists", icon: ListMusic },
  { to: "/integrations", label: "Integrations", icon: Plug },
  { to: "/settings", label: "Display", icon: Settings2 },
];

export function Layout() {
  const { connected } = useEvents();
  const { data: playback } = usePlaybackStatus();
  const { data: auth } = useAuthStatus();
  const hw = playback?.display;

  return (
    <div className="flex min-h-full">
      {/* Desktop sidebar */}
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-line px-4 py-6 md:flex">
        <div className="mb-8 flex items-center gap-2.5 px-2">
          <Disc3 className="h-5 w-5 text-accent" />
          <span className="text-sm font-semibold tracking-[0.18em]">PIXELFRAME</span>
        </div>
        <nav className="flex flex-col gap-0.5">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                cx(
                  "flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition",
                  isActive ? "bg-raised text-fg" : "text-muted hover:bg-raised/60 hover:text-fg",
                )
              }
            >
              <Icon className="h-4 w-4" />
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto space-y-2 px-2 text-xs text-muted">
          <div className="flex items-center gap-2">
            <span className={cx("h-1.5 w-1.5 rounded-full", connected ? "bg-ok" : "bg-danger")} />
            {connected ? "Connected" : "Reconnecting…"}
          </div>
          {hw && (
            <div className="flex items-center gap-2">
              <span className={cx("h-1.5 w-1.5 rounded-full", hw.hardware_connected ? "bg-ok" : hw.hardware_mode ? "bg-danger" : "bg-faint")} />
              {hw.hardware_mode ? (hw.hardware_connected ? "Matrix connected" : "Matrix offline") : "Simulator"}
            </div>
          )}
          {auth?.auth_enabled && (
            <button
              className="flex items-center gap-2 pt-2 hover:text-fg"
              onClick={async () => {
                await api.post("/api/auth/logout");
                window.location.reload();
              }}
            >
              <LogOut className="h-3.5 w-3.5" /> Sign out
            </button>
          )}
        </div>
      </aside>

      <main className="min-w-0 flex-1 px-4 pb-28 pt-6 sm:px-8 md:pb-10 md:pt-8">
        <div className="mx-auto max-w-6xl">
          <Outlet />
        </div>
      </main>

      {/* Mobile bottom navigation */}
      <nav className="fixed inset-x-0 bottom-0 z-40 flex border-t border-line bg-ink/95 pb-[env(safe-area-inset-bottom)] backdrop-blur md:hidden">
        {NAV.map(({ to, label, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) =>
              cx("flex flex-1 flex-col items-center gap-1 py-2.5 text-[10px]", isActive ? "text-fg" : "text-faint")
            }
          >
            <Icon className="h-5 w-5" />
            {label.split(" ")[0]}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
