import { useEffect, useRef } from "react";

/**
 * Quiet paper atmosphere: warm fill, slow-drifting light orbs, drafting grid,
 * grain, and a soft lamp that follows the pointer. The orbs give the frosted
 * glass surfaces behind them something soft to blur. No canvas, no particle
 * field — just depth. The lamp stays still under prefers-reduced-motion and
 * while the window is hidden.
 */
export function AmbientField() {
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const root = rootRef.current;
    if (!root) {
      return;
    }
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduceMotion) {
      return;
    }

    let frame = 0;
    let nextX = 50;
    let nextY = 38;

    function paint() {
      frame = 0;
      root?.style.setProperty("--lamp-x", `${nextX}%`);
      root?.style.setProperty("--lamp-y", `${nextY}%`);
    }

    function handleMove(event: PointerEvent) {
      nextX = Math.max(0, Math.min(100, (event.clientX / Math.max(1, window.innerWidth)) * 100));
      nextY = Math.max(0, Math.min(100, (event.clientY / Math.max(1, window.innerHeight)) * 100));
      if (frame === 0 && !document.hidden) {
        frame = window.requestAnimationFrame(paint);
      }
    }

    window.addEventListener("pointermove", handleMove, { passive: true });
    return () => {
      window.removeEventListener("pointermove", handleMove);
      if (frame !== 0) {
        window.cancelAnimationFrame(frame);
      }
    };
  }, []);

  return (
    <div ref={rootRef} className="ambient" aria-hidden="true">
      <div className="ambient-orbs">
        <span className="ambient-orb ambient-orb-mint" />
        <span className="ambient-orb ambient-orb-vermilion" />
        <span className="ambient-orb ambient-orb-glacier" />
        <span className="ambient-orb ambient-orb-gold" />
      </div>
      <div className="ambient-lamp" />
      <div className="ambient-grid" />
      <div className="ambient-grain" />
      <div className="ambient-vignette" />
    </div>
  );
}
