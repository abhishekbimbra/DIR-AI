import { useRef } from "react";
import type { KeyboardEvent } from "react";
import type { AppInfo, PolicyMode, Workspace } from "../types";
import { POLICY_OPTIONS } from "../lib/demoBackend";
import {
  ArrowUpRightIcon,
  CoreGlyphIcon,
  EyeIcon,
  FolderIcon,
  LockIcon,
  SparkIcon,
} from "./Icons";

interface SidebarProps {
  workspace: Workspace | null;
  policyMode: PolicyMode;
  appInfo: AppInfo | null;
  onPolicyChange: (mode: PolicyMode) => void;
  onPickWorkspace: () => void;
}

const POLICY_ICONS: Record<PolicyMode, typeof SparkIcon> = {
  "ask-all": SparkIcon,
  "auto-read": EyeIcon,
  "read-only": LockIcon,
};

export function Sidebar({
  workspace,
  policyMode,
  appInfo,
  onPolicyChange,
  onPickWorkspace,
}: SidebarProps) {
  const activePolicy = POLICY_OPTIONS.find((option) => option.value === policyMode);
  const policyRefs = useRef<Array<HTMLButtonElement | null>>([]);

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
        <div className="brand-mark" aria-hidden="true">
          <span className="brand-orbit" />
          <CoreGlyphIcon />
        </div>
        <div className="brand-copy">
          <h1>DIR-AI</h1>
          <p>Directory intelligence</p>
        </div>
        <span className="brand-chip">local</span>
      </header>

      <section className="sidebar-section">
        <p className="section-label">Workspace</p>
        <button type="button" className="workspace-card" onClick={onPickWorkspace}>
          <span className="workspace-icon">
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
          Approval policy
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
                <span className="policy-radio" aria-hidden="true" />
              </button>
            );
          })}
        </div>
        <p className="policy-description">{activePolicy?.description}</p>
      </section>

      <section className="sidebar-section sidebar-spacer">
        <p className="section-label">Guardrails</p>
        <div className="guardrail-card">
          <div className="guardrail-head">
            <span className="status-dot" aria-hidden="true" />
            <strong>Sandbox armed</strong>
            <span className="guardrail-tag">demo</span>
          </div>
          <dl className="guardrail-list">
            <div>
              <dt>Root</dt>
              <dd>{workspace ? "bound" : "unbound"}</dd>
            </div>
            <div>
              <dt>Network</dt>
              <dd>blocked</dd>
            </div>
            <div>
              <dt>Gate</dt>
              <dd>{policyMode}</dd>
            </div>
          </dl>
          <p className="guardrail-note">
            Simulated transcript until the CP9 WebSocket transport lands.
          </p>
        </div>
      </section>

      <footer className="sidebar-footer">
        <span>FE0 desktop shell</span>
        <span>
          {appInfo ? `${appInfo.platform} · Electron ${appInfo.electron}` : "browser preview"}
        </span>
      </footer>
    </aside>
  );
}
