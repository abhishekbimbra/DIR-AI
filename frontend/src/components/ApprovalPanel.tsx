import type { PendingApproval, PolicyMode } from "../types";
import { POLICY_LABELS } from "../lib/sessionOptions";
import { CheckIcon, ShieldIcon, XIcon } from "./Icons";

interface ApprovalPanelProps {
  approval: PendingApproval | null;
  policyMode: PolicyMode;
  onApprove: () => void;
  onDeny: () => void;
}

interface DiffLine {
  text: string;
  kind: "diff-meta" | "diff-hunk" | "diff-add" | "diff-remove" | "diff-context";
  oldNo: number | null;
  newNo: number | null;
}

const KIND_LABELS: Record<PendingApproval["kind"], string> = {
  read: "Read",
  write: "Write",
  edit: "Edit",
  command: "Command",
};

const HUNK_HEADER = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/;

export function ApprovalPanel({
  approval,
  policyMode,
  onApprove,
  onDeny,
}: ApprovalPanelProps) {
  if (!approval) {
    const gateRows = [
      {
        label: "Reads",
        value: policyMode === "ask-all" ? "prompt" : "free",
        tone: policyMode === "ask-all" ? "amber" : "green",
      },
      {
        label: "Writes + edits",
        value: policyMode === "read-only" ? "denied" : "prompt",
        tone: policyMode === "read-only" ? "red" : "amber",
      },
      {
        label: "Commands",
        value: policyMode === "read-only" ? "denied" : "prompt",
        tone: policyMode === "read-only" ? "red" : "amber",
      },
    ];

    return (
      <section className="approval-panel" aria-label="Approval queue">
        <header className="panel-header">
          <span className="panel-icon">
            <ShieldIcon />
          </span>
          <div className="panel-heading">
            <h2>Approval gate</h2>
            <p>Policy · {POLICY_LABELS[policyMode]}</p>
          </div>
          <span className="panel-status">Standby</span>
        </header>

        <div className="empty-approval">
          <div className="radar" aria-hidden="true">
            <span className="radar-ring radar-ring-one" />
            <span className="radar-ring radar-ring-two" />
            <span className="radar-core">
              <ShieldIcon />
            </span>
          </div>
          <strong>Gate is clear</strong>
          <p>
            Writes, edits, reads, and commands wait here with their full payload before anything
            runs.
          </p>
        </div>

        <div className="gate-list" aria-label="Current policy matrix">
          {gateRows.map((row) => (
            <div key={row.label} className="gate-row">
              <span>{row.label}</span>
              <span className={`gate-value tone-${row.tone}`}>
                <span className="gate-dose" aria-hidden="true" />
                {row.value}
              </span>
            </div>
          ))}
        </div>

        <p className="panel-note">
          Sandbox root is locked. Every decision is recorded in the session transcript.
        </p>
      </section>
    );
  }

  const diffLines = approval.diff ? annotateDiff(approval.diff) : [];
  const addedLines = diffLines.filter((line) => line.kind === "diff-add").length;
  const removedLines = diffLines.filter((line) => line.kind === "diff-remove").length;
  const approveLabel =
    approval.kind === "command"
      ? "Approve command"
      : approval.kind === "read"
        ? "Allow read"
        : "Approve change";

  return (
    <section className="approval-panel approval-active" aria-label="Pending approval">
      <header className="panel-header">
        <span className="panel-icon">
          <ShieldIcon />
        </span>
        <div className="panel-heading">
          <h2>Approval required</h2>
          <p>Policy · {POLICY_LABELS[policyMode]}</p>
        </div>
        <span className="panel-status panel-status-held">Held</span>
      </header>

      <div className="approval-card" key={approval.id}>
        <span className="approval-card-glow" aria-hidden="true" />
        <div className="approval-topline">
          <span className={`kind-chip kind-${approval.kind}`}>
            {KIND_LABELS[approval.kind]}
          </span>
          <span className="approval-target">{approval.target}</span>
        </div>

        <div className="approval-heading">
          <h3>{approval.summary}</h3>
          {approval.reason ? <p className="approval-reason">{approval.reason}</p> : null}
        </div>

        {diffLines.length > 0 ? (
          <div className="diff-shell">
            <div className="diff-bar">
              <span>Proposed diff</span>
              <span className="diff-stats">
                <span className="diff-stat-add">+{addedLines}</span>
                <span className="diff-stat-remove">−{removedLines}</span>
              </span>
            </div>
            <div className="diff-view" role="group" aria-label="Proposed diff">
              {diffLines.map((line, index) => (
                <div key={index} className={`diff-line ${line.kind}`}>
                  <span className="diff-no" aria-hidden="true">
                    {line.oldNo ?? ""}
                  </span>
                  <span className="diff-no" aria-hidden="true">
                    {line.newNo ?? ""}
                  </span>
                  <span className="diff-code">{line.text || " "}</span>
                </div>
              ))}
            </div>
          </div>
        ) : null}

        {approval.command ? (
          <div className="command-view">
            <div className="command-meta">
              <span>cwd</span>
              <code>{approval.cwd ?? "."}</code>
            </div>
            <pre>
              <span className="cmd-prompt" aria-hidden="true">
                $
              </span>{" "}
              {approval.command.join(" ")}
            </pre>
          </div>
        ) : null}

        <div className="approval-actions">
          <button type="button" className="button button-deny" onClick={onDeny}>
            <XIcon />
            Deny
          </button>
          <button type="button" className="button button-approve" onClick={onApprove}>
            <CheckIcon />
            {approveLabel}
          </button>
        </div>
        <p className="approval-footnote">
          Held locally · your decision is sent to the backend before the tool runs inside the
          sandbox.
        </p>
      </div>
    </section>
  );
}

function annotateDiff(diff: string): DiffLine[] {
  let oldNo = 0;
  let newNo = 0;
  return diff.split("\n").map((text) => {
    if (text.startsWith("---") || text.startsWith("+++")) {
      return { text, kind: "diff-meta", oldNo: null, newNo: null };
    }
    if (text.startsWith("@@")) {
      const match = HUNK_HEADER.exec(text);
      if (match) {
        oldNo = Number(match[1]);
        newNo = Number(match[2]);
      }
      return { text, kind: "diff-hunk", oldNo: null, newNo: null };
    }
    if (text.startsWith("+")) {
      return { text, kind: "diff-add", oldNo: null, newNo: newNo++ };
    }
    if (text.startsWith("-")) {
      return { text, kind: "diff-remove", oldNo: oldNo++, newNo: null };
    }
    return { text, kind: "diff-context", oldNo: oldNo++, newNo: newNo++ };
  });
}
