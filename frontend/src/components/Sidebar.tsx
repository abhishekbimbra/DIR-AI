import { useRef } from "react";
import type { KeyboardEvent } from "react";
import type { AppInfo, ConnectionStatus, PolicyMode, Workspace } from "../types";
import { POLICY_OPTIONS } from "../lib/sessionOptions";
import { BrandMark } from "./BrandMark";
import { ArrowUpRightIcon, CheckIcon, EyeIcon, FolderIcon, LockIcon, SparkIcon } from "./Icons";

interface SidebarProps {
  workspace: Workspace | null;
  policyMode: PolicyMode;
  appInfo: AppInfo | null;
  connectionStatus: ConnectionStatus;
  sessionError: string | null;
  onPolicyChange: (mode: PolicyMode) => void;
  onPickWorkspace: () => void;
}

const POLICY_ICONS: Record<PolicyMode, typeof SparkIcon> = {
  "ask-all": SparkIcon,
  "auto-read": EyeIcon,
  "read-only": LockIcon,
};

const GUARDRAIL_LABELS: Record<ConnectionStatus, { title: string; tag: string }> = {
  idle: { title: "Sandbox ready", tag: "Local" },
  connecting: { title: "Opening session", tag: "Local" },
  ready: { title: "Sandbox locked", tag: "Live" },
  error: { title: "Session offline", tag: "Offline" },
  closed: { title: "Session closed", tag: "Offline" },
};

function guardrailNote(
  connectionStatus: ConnectionStatus,
  sessionError: string | null,
): string {
  if (connectionStatus === "ready") {
    return "Loopback session active. Every mutation and command stops at the gate.";
  }
  if (connectionStatus === "connecting") {
    return "Starting the local backend and authenticating this window.";
  }
  if (connectionStatus === "error" || connectionStatus === "closed") {
    return sessionError ?? "Reconnect from the top bar to continue.";
  }
  return "Choose a workspace to open a sandboxed session.";
}

export function Sidebar({
  workspace,
  policyMode,
  appInfo,
  connectionStatus,
  sessionError,
  onPolicyChange,
  onPickWorkspace,
}: SidebarProps) {
  const activePolicy = POLICY_OPTIONS.find((option) => option.value === policyMode);
  const policyRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const guardrail = GUARDRAIL_LABELS[connectionStatus];
  const offline = connectionStatus === "error" || connectionStatus === "closed";

  function handlePolicyKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const isNext = event.key === "ArrowDown" || event.key === "ArrowRight";
    const isPrevious = event.key === "ArrowUp" || event.key === "ArrowLeft";
    if (!isNext && !isPrevious) {
      return;
    }
    event.preventDefault();
    const nextIndex =
      (index + (isNext ? 1 : -1) + POLICY_OPTIONS.length) % POLICY_OPTIONS.length;
    onPolicyChange(POLICY_OPTIONS[nextIndex].value);
    policyRefs.current[nextIndex]?.focus();
  }

  return (
    <aside className="sidebar">
      <header className="brand">
        <div className="brand-mark">
          <BrandMark />
        </div>
        <div className="brand-copy">
          <h1>DIR-AI</h1>
          <p>Directory intelligence</p>
        </div>
        <span className="brand-chip">
          <span className="brand-chip-dot" aria-hidden="true" />
          Local
        </span>
      </header>

      <section className="sidebar-section">
        <p className="section-label">
          <span>Workspace</span>
          <span className="section-count" aria-hidden="true">
            01
          </span>
        </p>
        <button type="button" className="workspace-card" onClick={onPickWorkspace}>
          <span className="workspace-icon" aria-hidden="true">
            <FolderIcon />
          </span>
          <span className="workspace-copy">
            <strong>{workspace ? workspace.name : "Choose a folder"}</strong>
            <span>{workspace ? workspace.path : "Sandboxed working root"}</span>
          </span>
          <span className="workspace-arrow" aria-hidden="true">
            <ArrowUpRightIcon />
          </span>
        </button>
      </section>

      <section className="sidebar-section">
        <p className="section-label" id="policy-label">
          <span>Approval policy</span>
          <span className="section-count" aria-hidden="true">
            02
          </span>
        </p>
        <div className="policy-list" role="radiogroup" aria-labelledby="policy-label">
          {POLICY_OPTIONS.map((option, index) => {
            const selected = option.value === policyMode;
            const PolicyIcon = POLICY_ICONS[option.value];
            return (
              <button
                key={option.value}
                ref={(node) => {
                  policyRefs.current[index] = node;
                }}
                type="button"
                role="radio"
                aria-checked={selected}
                tabIndex={selected ? 0 : -1}
                className={`policy-option${selected ? " is-selected" : ""}`}
                onClick={() => onPolicyChange(option.value)}
                onKeyDown={(event) => handlePolicyKeyDown(event, index)}
              >
                <span className="policy-icon" aria-hidden="true">
                  <PolicyIcon />
                </span>
                <span className="policy-copy">{option.label}</span>
                <span className="policy-check" aria-hidden="true">
                  {selected ? <CheckIcon /> : null}
                </span>
              </button>
            );
          })}
        </div>
        <p className="policy-description">{activePolicy?.description}</p>
      </section>

      <section className="sidebar-section sidebar-spacer">
        <p className="section-label">
          <span>Guardrails</span>
          <span className="section-count" aria-hidden="true">
            03
          </span>
        </p>
        <div className={`guardrail-card${offline ? " is-offline" : ""}`}>
          <div className="guardrail-head">
            <span className="status-dot" aria-hidden="true" />
            <strong>{guardrail.title}</strong>
            <span className="guardrail-tag">{guardrail.tag}</span>
          </div>
          <dl className="guardrail-list">
            <div>
              <dt>Root</dt>
              <dd>{workspace ? "bound" : "unbound"}</dd>
            </div>
            <div>
              <dt>Channel</dt>
              <dd>{connectionStatus === "ready" ? "loopback" : connectionStatus}</dd>
            </div>
            <div>
              <dt>Gate</dt>
              <dd>{policyMode}</dd>
            </div>
          </dl>
          <p className="guardrail-note">{guardrailNote(connectionStatus, sessionError)}</p>
        </div>
      </section>

      <footer className="sidebar-footer">
        <span>Local desktop session</span>
        <span>
          {appInfo ? `${appInfo.platform} · Electron ${appInfo.electron}` : "browser preview"}
        </span>
      </footer>
    </aside>
  );
}
