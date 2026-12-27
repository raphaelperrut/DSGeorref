import { useEffect, useRef } from "react";

/** Now, and again every so often while the page is in sight. */
export function useEvery(seconds: number, action: () => void) {
  const latest = useRef(action);
  useEffect(() => { latest.current = action; });
  useEffect(() => {
    const again = () => { if (document.visibilityState === "visible") latest.current(); };
    latest.current();
    const timer = window.setInterval(again, seconds * 1000);
    document.addEventListener("visibilitychange", again);
    return () => { window.clearInterval(timer); document.removeEventListener("visibilitychange", again); };
  }, [seconds]);
}
