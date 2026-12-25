import { useEffect, useRef } from "react";

const idleMs = 60_000;
// Count focused reading time up to one minute after each interaction.
export function useReviewTime(enabled: boolean) {
  const elapsed = useRef<() => number>(() => 0);
  useEffect(() => {
    if (!enabled) return;
    let total = 0;
    let start: number | null = null;
    function update() {
      const now = performance.now();
      if (start !== null) total += Math.min(idleMs, now - start);
      start = document.hasFocus() && !document.hidden ? now : null;
    }
    update();
    elapsed.current = () => {
      const current =
        start === null ? 0 : Math.min(idleMs, performance.now() - start);
      return Math.min(86400, Math.floor((total + current) / 1000));
    };
    const events = [
      "focus",
      "blur",
      "keydown",
      "pointerdown",
      "scroll",
      "visibilitychange",
    ];
    events.forEach((event) => window.addEventListener(event, update, true));
    return () =>
      events.forEach((event) =>
        window.removeEventListener(event, update, true),
      );
  }, [enabled]);
  return () => elapsed.current();
}
