import { useQueryClient } from "@tanstack/react-query";
import { Disc3, Lock } from "lucide-react";
import { useEffect, useState } from "react";
import { BrowserRouter, Route, Routes } from "react-router";
import { api } from "./api/client";
import { keys, useAuthStatus } from "./api/hooks";
import { Layout } from "./components/Layout";
import { ToastProvider } from "./components/Toasts";
import { Button, ErrorNote, Spinner } from "./components/ui";
import { EventsProvider } from "./lib/events";
import { Dashboard } from "./pages/Dashboard";
import { Editor } from "./pages/Editor";
import { Integrations } from "./pages/Integrations";
import { Library } from "./pages/Library";
import { Playlists } from "./pages/Playlists";
import { Settings } from "./pages/Settings";

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="library" element={<Library />} />
        <Route path="library/:id/edit" element={<Editor />} />
        <Route path="playlists" element={<Playlists />} />
        <Route path="integrations" element={<Integrations />} />
        <Route path="settings" element={<Settings />} />
        <Route path="*" element={<Dashboard />} />
      </Route>
    </Routes>
  );
}

export function App() {
  const { data: auth, isLoading, isError } = useAuthStatus();
  const qc = useQueryClient();

  useEffect(() => {
    const onUnauthorized = () => qc.invalidateQueries({ queryKey: keys.auth });
    window.addEventListener("pixelframe:unauthorized", onUnauthorized);
    return () => window.removeEventListener("pixelframe:unauthorized", onUnauthorized);
  }, [qc]);

  if (isLoading)
    return (
      <div className="flex h-full items-center justify-center">
        <Spinner />
      </div>
    );
  if (isError)
    return (
      <div className="flex h-full items-center justify-center p-6">
        <ErrorNote>Can't reach the PIXELFRAME service. Is the backend running?</ErrorNote>
      </div>
    );
  if (auth?.auth_enabled && !auth.authenticated) return <Login />;

  return (
    <EventsProvider>
      <ToastProvider>
        <BrowserRouter>
          <AppRoutes />
        </BrowserRouter>
      </ToastProvider>
    </EventsProvider>
  );
}

function Login() {
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const qc = useQueryClient();
  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.post("/api/auth/login", { password });
      await qc.invalidateQueries({ queryKey: keys.auth });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="flex h-full items-center justify-center p-6">
      <form
        className="card w-full max-w-sm space-y-5 p-7"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <div className="flex items-center gap-2.5">
          <Disc3 className="h-5 w-5 text-accent" />
          <span className="text-sm font-semibold tracking-[0.18em]">PIXELFRAME</span>
        </div>
        <p className="text-sm text-muted">Enter the access password for this frame.</p>
        {error && <ErrorNote>{error}</ErrorNote>}
        <input type="password" autoFocus className="input" placeholder="Password" value={password} onChange={(e) => setPassword(e.target.value)} aria-label="Password" />
        <Button variant="primary" className="w-full" loading={busy} icon={<Lock className="h-4 w-4" />}>
          Unlock
        </Button>
      </form>
    </div>
  );
}
