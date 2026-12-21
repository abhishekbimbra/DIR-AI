import type { PolicyMode, Workspace } from "../types";
import { POLICY_LABELS, SUGGESTIONS } from "../lib/demoBackend";
import { ArrowUpRightIcon, CoreGlyphIcon } from "./Icons";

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
        <div className="core-stage" aria-hidden="true">
          <span className="core-ring ring-outer" />
          <span className="core-ring ring-middle" />
          <span className="core-ring ring-inner" />
          <span className="core-orb">
            <CoreGlyphIcon />
          </span>
          <span className="core-tag">
            <span className="core-tag-dot" />
            Core idle
          </span>
        </div>

        <div className="welcome-copy">
          <p className="welcome-kicker">
            <span className="live-dot" aria-hidden="true" />
            Local-first coding intelligence
          </p>
          <h2>
            Read the room.
            <span>Then change the code.</span>
          </h2>
          <p className="welcome-sub">
            DIR-AI maps your workspace, drafts precise diffs, and freezes every
            mutation at an approval gate before anything touches disk.
          </p>
          <div className="welcome-meta">
            <span className="meta-chip">
              <span className="meta-chip-key">root</span>
              {workspace ? workspace.name : "unbound"}
            </span>
            <span className="meta-chip">
              <span className="meta-chip-key">gate</span>
              {POLICY_LABELS[policyMode]}
            </span>
          </div>
        </div>
      </div>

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
    </section>
  );
}
