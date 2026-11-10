import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { ToastContext } from "./toastContext";

type ToastMessage = { id: number; message: string };
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<ToastMessage | null>(null);
  const [paused, setPaused] = useState(false);
  const nextId = useRef(0);
  const remainingMs = useRef(4000);
  const timerStartedAt = useRef(0);
  const showToast = useCallback((message: string) => {
    nextId.current += 1;
    setToast({ id: nextId.current, message });
    setPaused(false);
  }, []);
  useEffect(() => {
    if (toast) remainingMs.current = 4000;
  }, [toast]);
  useEffect(() => {
    if (!toast || paused) return;
    timerStartedAt.current = Date.now();
    const timer = window.setTimeout(() => setToast(null), remainingMs.current);
    return () => window.clearTimeout(timer);
  }, [paused, toast]);
  const pause = () => {
    remainingMs.current = Math.max(0, remainingMs.current - (Date.now() - timerStartedAt.current));
    setPaused(true);
  };
  const resume = () => setPaused(false);
  return <ToastContext.Provider value={{ showToast }}>
    {children}
    <div className="toast-region" aria-live="polite" aria-atomic="true">
      {toast && <div className="toast" onMouseEnter={pause} onMouseLeave={resume}>{toast.message}</div>}
    </div>
  </ToastContext.Provider>;
}
