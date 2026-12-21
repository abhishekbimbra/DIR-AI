import type { PendingApproval, PolicyMode } from "../types";
import { CheckIcon, ShieldIcon, XIcon } from "./Icons";

interface ApprovalPanelProps {
  approval: PendingApproval | null;
  policyMode: PolicyMode;
  onApprove: () => void;
  onDeny: () => void;
}

const KIND_LABELS: Record<PendingApproval["kind"], string> = {
  read: "Read",
  write: "Write",
  edit: "Edit",
  command: "Command",
};

export function ApprovalPanel({
  approval,
  policyMode,
  onApprove,
  onDeny,
}: ApprovalPanelProps) {
  if (!approval) {
    return (
      <section className="approval-panel" aria-label="Approval queue">
        <header className="panel-header">
          <span className="panel-icon">
            <ShieldIcon />
          </span>
          <div>
            <h2>Approval queue</h2>
            <p>Policy: {policyMode}</p>
          </div>
        </header>
        <div className="empty-approval">
          <div className="empty-ring" aria-hidden="true">
            <ShieldIcon />
          </div>
          <strong>No pending requests</strong>
          <p>
            Writes, edits, reads, and commands that need confirmation will appear
            here with their full payload.
          </p>
        </div>
      </section>
    );
  }

  return (
    <section className="approval-panel approval-active" aria-label="Pending approval">
      <header className="panel-header">
        <span className="panel-icon">
          <ShieldIcon />
        </span>
        <div>
          <h2>Approval required</h2>
          <p>Policy: {policyMode}</p>
        </div>
      </header>

      <div className="approval-card">
        <div className="approval-topline">
          <span className={`kind-chip kind-${approval.kind}`}>
            {KIND_LABELS[approval.kind]}
          </span>
          <span className="approval-target">{approval.target}</span>
        </div>
        <h3>{approval.summary}</h3>
        {approval.reason ? <p className="approval-reason">{approval.reason}</p> : null}

        {approval.diff ? (
          <pre className="diff-view" aria-label="Proposed diff">
            {approval.diff.split("\n").map((line, index) => (
              <span key={index} className={diffLineClass(line)}>
                {line || " "}
                {"\n"}
              </span>
            ))}
          </pre>
        ) : null}

        {approval.command ? (
          <div className="command-view">
            <p className="command-cwd">cwd: {approval.cwd ?? "."}</p>
            <pre>{approval.command.join(" ")}</pre>
          </div>
        ) : null}

        <div className="approval-actions">
          <button type="button" className="button button-deny" onClick={onDeny}>
            <XIcon />
            Deny
          </button>
          <button type="button" className="button button-approve" onClick={onApprove}>
            <CheckIcon />
            Approve
          </button>
        </div>
      </div>
    </section>
  );
}

function diffLineClass(line: string): string {
  if (line.startsWith("+++") || line.startsWith("---")) {
    return "diff-meta";
  }
  if (line.startsWith("@@")) {
    return "diff-hunk";
  }
  if (line.startsWith("+")) {
    return "diff-add";
  }
  if (line.startsWith("-")) {
    return "diff-remove";
  }
  return "diff-context";
}
