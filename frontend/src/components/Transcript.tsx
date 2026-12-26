import { useEffect, useRef } from "react";
import type { ReactNode } from "react";
import type { Message } from "../types";
import { BrandMark } from "./BrandMark";
import { UserIcon } from "./Icons";

interface TranscriptProps {
  messages: Message[];
  busy: boolean;
}

const ROLE_LABELS: Record<Message["role"], string> = {
  user: "You",
  assistant: "DIR-AI",
  system: "Session",
};

const INLINE_TOKEN = /(\*\*[^*]+\*\*|`[^`]+`)/g;

export function Transcript({ messages, busy }: TranscriptProps) {
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    endRef.current?.scrollIntoView({
      behavior: reduceMotion ? "auto" : "smooth",
      block: "end",
    });
  }, [messages, busy]);

  const showThinking = busy && !messages.some((message) => message.streaming);

  return (
    <div className="transcript" role="log" aria-live="polite" aria-relevant="additions">
      {messages.map((message) => {
        if (message.role === "system") {
          return (
            <article key={message.id} className="message message-system">
              <div className="message-body">
                <span className="system-dot" aria-hidden="true" />
                <span>{renderContent(message.content)}</span>
              </div>
            </article>
          );
        }

        const isAssistant = message.role === "assistant";
        return (
          <article
            key={message.id}
            className={`message message-${message.role}${message.streaming ? " is-streaming" : ""}`}
          >
            <div
              className={`message-avatar ${isAssistant ? "avatar-assistant" : "avatar-user"}`}
              aria-hidden="true"
            >
              {isAssistant ? <BrandMark /> : <UserIcon />}
            </div>
            <div className="message-stack">
              <div className="message-meta">
                <span>{ROLE_LABELS[message.role]}</span>
                <time dateTime={message.createdAt}>{formatTime(message.createdAt)}</time>
              </div>
              <div className="message-body">
                {message.content ? renderContent(message.content) : null}
                {message.streaming ? (
                  <span className="streaming-caret" aria-hidden="true" />
                ) : null}
              </div>
            </div>
          </article>
        );
      })}

      {showThinking ? (
        <article
          className="message message-assistant message-pending"
          aria-label="DIR-AI is composing a reply"
        >
          <div className="message-avatar avatar-assistant" aria-hidden="true">
            <BrandMark />
          </div>
          <div className="message-stack">
            <div className="message-meta">
              <span>DIR-AI</span>
            </div>
            <div className="thinking" aria-hidden="true">
              <span className="thinking-bars">
                <span />
                <span />
                <span />
                <span />
              </span>
              <span className="thinking-label">Synthesizing</span>
            </div>
          </div>
        </article>
      ) : null}
      <div ref={endRef} />
    </div>
  );
}

function renderContent(content: string): ReactNode {
  return content.split(/\n{2,}/).map((paragraph, index) => (
    <p key={index}>{renderInline(paragraph)}</p>
  ));
}

function renderInline(text: string): ReactNode[] {
  return text.split(INLINE_TOKEN).map((part, index) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={index}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return <code key={index}>{part.slice(1, -1)}</code>;
    }
    return part;
  });
}

function formatTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}
