import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { useEvents } from "../lib/events";
import { cx } from "../lib/format";

interface Toast {
  id: number;
  message: string;
  tone: "info" | "error";
}

const ToastContext = createContext<(message: string, tone?: Toast["tone"]) => void>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((message: string, tone: Toast["tone"] = "info") => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t.slice(-2), { id, message, tone }]);
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4500);
  }, []);

  // Surface playback errors pushed by the server
  const { lastError } = useEvents();
  useEffect(() => {
    if (lastError) push(lastError.message, "error");
  }, [lastError, push]);

  return (
    <ToastContext.Provider value={push}>
      {children}
      <div className="pointer-events-none fixed inset-x-0 bottom-20 z-[60] flex flex-col items-center gap-2 px-4 md:bottom-6">
        {toasts.map((t) => (
          <div
            key={t.id}
            role="status"
            className={cx(
              "pointer-events-auto max-w-md rounded-lg border px-4 py-2.5 text-sm shadow-2xl",
              t.tone === "error" ? "border-danger/40 bg-[#2a1413] text-danger" : "border-line bg-raised text-fg",
            )}
          >
            {t.message}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast() {
  return useContext(ToastContext);
}
