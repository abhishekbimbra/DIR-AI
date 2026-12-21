import { useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import { CommandIcon, SendIcon } from "./Icons";

interface ComposerProps {
  disabled: boolean;
  busy: boolean;
  onSend: (text: string) => void;
}

const MAX_INPUT_HEIGHT = 156;

export function Composer({ disabled, busy, onSend }: ComposerProps) {
  const [text, setText] = useState("");
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const canSend = !disabled && !busy && text.trim().length > 0;

  useEffect(() => {
    const input = inputRef.current;
    if (!input) {
      return;
    }
    input.style.height = "0px";
    input.style.height = `${Math.min(input.scrollHeight, MAX_INPUT_HEIGHT)}px`;
  }, [text]);

  useEffect(() => {
    function handleShortcut(event: globalThis.KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        inputRef.current?.focus();
      }
    }
    window.addEventListener("keydown", handleShortcut);
    return () => window.removeEventListener("keydown", handleShortcut);
  }, []);

  function submit(event?: FormEvent) {
    event?.preventDefault();
    const trimmed = text.trim();
    if (!trimmed || disabled || busy) {
      return;
    }
    setText("");
    onSend(trimmed);
    inputRef.current?.focus();
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  return (
    <div className={`composer-wrap${disabled ? " is-blocked" : ""}`}>
      <form className="composer" onSubmit={submit}>
        <span className="composer-glyph" aria-hidden="true">
          <CommandIcon />
        </span>
        <textarea
          ref={inputRef}
          value={text}
          rows={1}
          placeholder={
            disabled
              ? "Resolve the pending request to continue…"
              : "Ask DIR-AI to inspect, edit, or run something…"
          }
          aria-label="Message DIR-AI"
          disabled={disabled}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={handleKeyDown}
        />
        <button
          type="submit"
          className="send-button"
          aria-label="Send message"
          disabled={!canSend}
        >
          <SendIcon />
        </button>
      </form>
      <div className="composer-foot">
        <p className="composer-hint">
          <kbd>Enter</kbd> send <span aria-hidden="true">·</span> <kbd>Shift</kbd>+
          <kbd>Enter</kbd> newline
        </p>
        <p className="composer-hint">
          <kbd>Ctrl</kbd>+<kbd>K</kbd> focus <span aria-hidden="true">·</span> demo
          engine, no file writes
        </p>
      </div>
    </div>
  );
}
