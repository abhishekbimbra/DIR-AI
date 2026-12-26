import type { PolicyMode, Workspace } from "../types";
import { POLICY_LABELS, SUGGESTIONS } from "../lib/sessionOptions";
import { BrandMark } from "./BrandMark";
import { ArrowUpRightIcon } from "./Icons";

interface WelcomeStageProps {
  workspace: Workspace | null;
  policyMode: PolicyMode;
  disabled: boolean;
  onSuggestion: (prompt: string) => void;
}

export function WelcomeStage({
  workspace,
  policyMode,
  disabled,
  onSuggestion,
}: WelcomeStageProps) {
  return (
    <section className="welcome-stage" aria-label="Start a session">
      <div className="welcome-hero">
        <div className="welcome-copy">
          <p className="welcome-kicker">
            <span className="kicker-mark" aria-hidden="true" />
            Local-first coding intelligence
          </p>
          <h2>
            Read the room.
            <em>Then change the code.</em>
          </h2>
          <p className="welcome-sub">
            DIR-AI maps your workspace, drafts precise diffs, and holds every mutation at an
            approval gate before anything touches disk.
          </p>
          <div className="welcome-meta">
            <span className="meta-chip">
              <span className="meta-chip-key">Root</span>
              {workspace ? workspace.name : "unbound"}
            </span>
            <span className="meta-chip">
              <span className="meta-chip-key">Gate</span>
              {POLICY_LABELS[policyMode]}
            </span>
          </div>
        </div>

        <div className="dial" aria-hidden="true">
          <svg className="dial-ticks" viewBox="0 0 200 200">
            <circle
              cx="100"
              cy="100"
              r="94"
              fill="none"
              stroke="currentColor"
              strokeWidth="1"
              strokeDasharray="1 6.5"
            />
            <circle
              cx="100"
              cy="100"
              r="72"
              fill="none"
              stroke="currentColor"
              strokeWidth="0.75"
              opacity="0.45"
            />
            <circle
              className="dial-arc"
              cx="100"
              cy="100"
              r="83"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.4"
              strokeLinecap="round"
              strokeDasharray="112 410"
            />
          </svg>
          <span className="dial-orbit">
            <span className="dial-orbit-dot" />
          </span>
          <span className="dial-core">
            <BrandMark />
          </span>
          <span className="dial-caption">
            <span className="dial-caption-dot" />
            Core idle
          </span>
        </div>
      </div>

      <div className="prompt-section">
        <p className="section-label prompt-label">
          <span>Start with a prompt</span>
          <span className="section-count" aria-hidden="true">
            03
          </span>
        </p>
        <div className="prompt-deck" aria-label="Suggested starting points">
          {SUGGESTIONS.map((suggestion, index) => (
            <button
              key={suggestion.id}
              type="button"
              className={`prompt-card tone-${suggestion.tone}`}
              disabled={disabled}
              onClick={() => onSuggestion(suggestion.prompt)}
            >
              <span className="prompt-index" aria-hidden="true">
                {String(index + 1).padStart(2, "0")}
              </span>
              <span className="prompt-copy">
                <strong>{suggestion.label}</strong>
                <span>{suggestion.meta}</span>
              </span>
              <span className="prompt-arrow" aria-hidden="true">
                <ArrowUpRightIcon />
              </span>
            </button>
          ))}
        </div>
      </div>
    </section>
  );
}
