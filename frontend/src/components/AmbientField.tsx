import { useEffect, useRef } from "react";

interface Particle {
  x: number;
  y: number;
  vx: number;
  vy: number;
  r: number;
  tone: number;
  phase: number;
}

const NODE_COUNT = 52;
const LINK_DISTANCE = 148;
const POINTER_DISTANCE = 188;
const TONES = [
  "rgba(116, 231, 255,",
  "rgba(179, 156, 255,",
  "rgba(255, 200, 87,",
];

/**
 * Fixed, pointer-reactive constellation behind the app. Drawn on a single
 * canvas at <=30fps with a capped DPR; respects prefers-reduced-motion and
 * pauses while the window is hidden so it never competes with the UI.
 */
export function AmbientField() {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) {
      return;
    }
    const context = canvas.getContext("2d");
    if (!context) {
      return;
    }

    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const pointer = { x: 0.5, y: 0.5 };
    let width = 1;
    let height = 1;
    let dpr = 1;
    let particles: Particle[] = [];
    let frame = 0;
    let lastTime = 0;
    let destroyed = false;

    function seed() {
      particles = Array.from({ length: NODE_COUNT }, (_, index) => ({
        x: Math.random() * width,
        y: Math.random() * height,
        vx: (Math.random() - 0.5) * 0.16,
        vy: (Math.random() - 0.5) * 0.16,
        r: Math.random() * 1.35 + 0.65,
        tone: index % 8 === 0 ? 2 : index % 5 === 0 ? 1 : 0,
        phase: Math.random() * Math.PI * 2,
      }));
    }

    function resize() {
      const rect = canvas?.getBoundingClientRect();
      if (!canvas || !rect) {
        return;
      }
      width = Math.max(1, rect.width);
      height = Math.max(1, rect.height);
      dpr = Math.min(window.devicePixelRatio || 1, 1.75);
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      if (particles.length === 0) {
        seed();
      } else {
        for (const particle of particles) {
          particle.x = Math.min(particle.x, width);
          particle.y = Math.min(particle.y, height);
        }
      }
    }

    function paint(time: number, delta: number) {
      if (!context) {
        return;
      }
      context.setTransform(dpr, 0, 0, dpr, 0, 0);
      context.clearRect(0, 0, width, height);

      const pointerX = pointer.x * width;
      const pointerY = pointer.y * height;

      for (const particle of particles) {
        if (delta > 0) {
          particle.x += particle.vx * delta;
          particle.y += particle.vy * delta;
          if (particle.x < -18) particle.x = width + 18;
          if (particle.x > width + 18) particle.x = -18;
          if (particle.y < -18) particle.y = height + 18;
          if (particle.y > height + 18) particle.y = -18;
        }
      }

      context.lineWidth = 0.7;
      for (let i = 0; i < particles.length; i += 1) {
        const first = particles[i];
        for (let j = i + 1; j < particles.length; j += 1) {
          const second = particles[j];
          const dx = first.x - second.x;
          const dy = first.y - second.y;
          const distanceSquared = dx * dx + dy * dy;
          if (distanceSquared < LINK_DISTANCE * LINK_DISTANCE) {
            const alpha = (1 - Math.sqrt(distanceSquared) / LINK_DISTANCE) * 0.16;
            context.strokeStyle = `rgba(122, 205, 255, ${alpha.toFixed(3)})`;
            context.beginPath();
            context.moveTo(first.x, first.y);
            context.lineTo(second.x, second.y);
            context.stroke();
          }
        }

        if (delta > 0) {
          const pdx = first.x - pointerX;
          const pdy = first.y - pointerY;
          const pdistSq = pdx * pdx + pdy * pdy;
          if (pdistSq < POINTER_DISTANCE * POINTER_DISTANCE) {
            const alpha = (1 - Math.sqrt(pdistSq) / POINTER_DISTANCE) * 0.28;
            context.strokeStyle = `rgba(116, 231, 255, ${alpha.toFixed(3)})`;
            context.beginPath();
            context.moveTo(first.x, first.y);
            context.lineTo(pointerX, pointerY);
            context.stroke();
          }
        }
      }

      for (const particle of particles) {
        const flicker = delta > 0 ? 0.42 + 0.28 * Math.sin(time * 0.0007 + particle.phase) : 0.5;
        context.fillStyle = `${TONES[particle.tone]}${flicker.toFixed(3)})`;
        context.beginPath();
        context.arc(particle.x, particle.y, particle.r, 0, Math.PI * 2);
        context.fill();
      }
    }

    function loop(time: number) {
      if (destroyed || document.hidden) {
        return;
      }
      frame = window.requestAnimationFrame(loop);
      if (lastTime === 0) {
        lastTime = time;
        paint(time, 0);
        return;
      }
      const elapsed = time - lastTime;
      if (elapsed < 30) {
        return;
      }
      lastTime = time;
      paint(time, Math.min(elapsed / 16.67, 2));
    }

    function handleResize() {
      resize();
      if (reduceMotion) {
        paint(0, 0);
      }
    }

    function handlePointerMove(event: PointerEvent) {
      pointer.x = event.clientX / Math.max(1, window.innerWidth);
      pointer.y = event.clientY / Math.max(1, window.innerHeight);
    }

    function handleVisibility() {
      if (reduceMotion) {
        return;
      }
      window.cancelAnimationFrame(frame);
      if (!document.hidden) {
        lastTime = 0;
        frame = window.requestAnimationFrame(loop);
      }
    }

    resize();
    if (reduceMotion) {
      paint(0, 0);
    } else {
      window.addEventListener("pointermove", handlePointerMove, { passive: true });
      frame = window.requestAnimationFrame(loop);
    }
    window.addEventListener("resize", handleResize);
    document.addEventListener("visibilitychange", handleVisibility);

    return () => {
      destroyed = true;
      window.cancelAnimationFrame(frame);
      window.removeEventListener("resize", handleResize);
      window.removeEventListener("pointermove", handlePointerMove);
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, []);

  return (
    <div className="ambient" aria-hidden="true">
      <div className="ambient-orb ambient-orb-cyan" />
      <div className="ambient-orb ambient-orb-violet" />
      <div className="ambient-orb ambient-orb-amber" />
      <div className="ambient-grid" />
      <canvas ref={canvasRef} className="ambient-canvas" />
      <div className="ambient-vignette" />
    </div>
  );
}
