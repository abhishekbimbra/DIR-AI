import { useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import { SUGGESTIONS } from "../lib/demoBackend";
import { SendIcon } from "./Icons";

interface ComposerProps {
  disabled: boolean;
  busy: boolean;
  onSend: (text: string) => void;
  onSuggestion: (text: string) => void;
  showSuggestions: boolean;
}

export function Composer({
  disabled,
  busy,
  onSend,
  onSuggestion,
  showSuggestions,
}: ComposerProps) {
  const [text, setText] = useState("");
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const canSend = !disabled && !busy && text.trim().length > 0;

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
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  }

  return (
    <div className="composer-wrap">
      {showSuggestions ? (
        <div className="suggestions" aria-label="Suggested prompts">
          {SUGGESTIONS.map((suggestion) => (
            <button
              key={suggestion}
              type="button"
              className="suggestion-chip"
              disabled={disabled || busy}
              onClick={() => onSuggestion(suggestion)}
            >
              {suggestion}
            </button>
          ))}
        </div>
      ) : null}
      <form className="composer" onSubmit={submit}>
        <textarea
          ref={inputRef}
          value={text}
          rows={1}
          placeholder={
            disabled
              ? "Resolve the pending approval to continue…"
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
      <p className="composer-hint">
        Enter sends · Shift+Enter adds a line · Demo responses never touch your files
      </p>
    </div>
  );
}
