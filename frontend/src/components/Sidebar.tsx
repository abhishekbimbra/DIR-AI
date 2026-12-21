import type { AppInfo, PolicyMode, Workspace } from "../types";
import { POLICY_OPTIONS } from "../lib/demoBackend";
import { FolderIcon } from "./Icons";

interface SidebarProps {
  workspace: Workspace | null;
  policyMode: PolicyMode;
  appInfo: AppInfo | null;
  onPolicyChange: (mode: PolicyMode) => void;
  onPickWorkspace: () => void;
}

export function Sidebar({
  workspace,
  policyMode,
  appInfo,
  onPolicyChange,
  onPickWorkspace,
}: SidebarProps) {
  const activePolicy = POLICY_OPTIONS.find((option) => option.value === policyMode);

  return (
    <aside className="sidebar">
      <header className="brand">
        <div className="brand-mark" aria-hidden="true">
          <span />
        </div>
        <div>
          <h1>DIR-AI</h1>
          <p>Directory intelligence</p>
        </div>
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
        </button>
      </section>

      <section className="sidebar-section">
        <p className="section-label" id="policy-label">
          Approval policy
        </p>
        <div className="policy-list" role="radiogroup" aria-labelledby="policy-label">
          {POLICY_OPTIONS.map((option) => {
            const selected = option.value === policyMode;
            return (
              <button
                key={option.value}
                type="button"
                role="radio"
                aria-checked={selected}
                className={`policy-option${selected ? " is-selected" : ""}`}
                onClick={() => onPolicyChange(option.value)}
              >
                <span className="policy-radio" aria-hidden="true" />
                <span>{option.label}</span>
              </button>
            );
          })}
        </div>
        <p className="policy-description">{activePolicy?.description}</p>
      </section>

      <section className="sidebar-section sidebar-spacer">
        <div className="demo-card">
          <div className="demo-card-title">
            <span className="status-dot" aria-hidden="true" />
            <strong>Demo mode</strong>
          </div>
          <p>
            Simulated transcript and approval flow. The real WebSocket backend
            connects after backend CP9.
          </p>
        </div>
      </section>

      <footer className="sidebar-footer">
        <span>FE0 desktop shell</span>
        <span>
          {appInfo
            ? `${appInfo.platform} · Electron ${appInfo.electron}`
            : "browser preview"}
        </span>
      </footer>
    </aside>
  );
}
