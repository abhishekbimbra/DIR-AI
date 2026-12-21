import { useEffect, useRef, useState } from "react";
import { CoreGlyphIcon } from "./Icons";

interface BootSequenceProps {
  onDone: () => void;
}

const HOLD_MS = 1220;
const FADE_MS = 440;

export function BootSequence({ onDone }: BootSequenceProps) {
  const [leaving, setLeaving] = useState(false);
  const skipRef = useRef<() => void>(() => undefined);

  useEffect(() => {
    let active = true;
    let finished = false;
    const timers: number[] = [];

    const leave = () => {
      if (!active || finished) {
        return;
      }
      finished = true;
      setLeaving(true);
      timers.push(
        window.setTimeout(() => {
          if (active) {
            onDone();
          }
        }, FADE_MS),
      );
    };

    skipRef.current = leave;
    timers.push(window.setTimeout(leave, HOLD_MS));

    const handleKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" || event.key === "Enter" || event.key === " ") {
        leave();
      }
    };
    window.addEventListener("keydown", handleKey);

    return () => {
      active = false;
      skipRef.current = () => undefined;
      for (const timer of timers) {
        window.clearTimeout(timer);
      }
      window.removeEventListener("keydown", handleKey);
    };
  }, [onDone]);

  return (
    <div
      className={`boot${leaving ? " is-leaving" : ""}`}
      role="status"
      aria-label="DIR-AI is starting"
    >
      <div className="boot-grid" aria-hidden="true" />
      <div className="boot-center">
        <div className="boot-sigil" aria-hidden="true">
          <span className="boot-ring boot-ring-one" />
          <span className="boot-ring boot-ring-two" />
          <span className="boot-ring boot-ring-three" />
          <span className="boot-core">
            <CoreGlyphIcon />
          </span>
        </div>
        <p className="boot-kicker">Directory intelligence engine</p>
        <h1 className="boot-title">
          <span>DIR</span>
          <span className="boot-title-accent">AI</span>
        </h1>
        <p className="boot-status">Calibrating sandbox · demo channel</p>
        <div className="boot-progress" aria-hidden="true">
          <span />
        </div>
        <div className="boot-lines" aria-hidden="true">
          <span>Root policy</span>
          <span>Approval gate</span>
          <span>Event stream</span>
        </div>
      </div>
      <button
        type="button"
        className="boot-skip"
        onClick={() => skipRef.current()}
      >
        Skip intro <span aria-hidden="true">Esc</span>
      </button>
    </div>
  );
}
