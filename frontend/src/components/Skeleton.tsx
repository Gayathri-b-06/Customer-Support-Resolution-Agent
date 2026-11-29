import { useEffect, useState } from "react";

export function Skeleton({ lines = 3, label = "Loading" }: { lines?: number; label?: string }) {
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setVisible(true), 300);
    return () => window.clearTimeout(timer);
  }, []);
  if (!visible) return null;
  return <div className="content-skeleton" role="status" aria-label={label} aria-busy="true">
    {Array.from({ length: Math.max(0, lines) }, (_, index) => <span key={index} />)}
  </div>;
}
