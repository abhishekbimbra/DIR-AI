import { useEffect, useRef } from "react";
import type { Message } from "../types";

interface TranscriptProps {
  messages: Message[];
  busy: boolean;
}

const ROLE_LABELS: Record<Message["role"], string> = {
  user: "You",
  assistant: "DIR-AI",
  system: "Session",
};

export function Transcript({ messages, busy }: TranscriptProps) {
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy]);

  return (
    <div className="transcript" aria-live="polite">
      {messages.map((message) => (
        <article key={message.id} className={`message message-${message.role}`}>
          <div className="message-meta">
            <span>{ROLE_LABELS[message.role]}</span>
            <time dateTime={message.createdAt}>{formatTime(message.createdAt)}</time>
          </div>
          <div className="message-body">{message.content}</div>
        </article>
      ))}
      {busy ? (
        <article className="message message-assistant message-pending" aria-label="DIR-AI is thinking">
          <div className="message-meta">
            <span>DIR-AI</span>
          </div>
          <div className="typing-dots" aria-hidden="true">
            <span />
            <span />
            <span />
          </div>
        </article>
      ) : null}
      <div ref={endRef} />
    </div>
  );
}

function formatTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}
