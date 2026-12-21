import type { DemoReply, PendingApproval, PolicyMode, Suggestion } from "../types";

export const POLICY_OPTIONS: ReadonlyArray<{
  value: PolicyMode;
  label: string;
  description: string;
}> = [
  {
    value: "ask-all",
    label: "Ask all",
    description: "Every read, write, edit, and command stops at the approval gate.",
  },
  {
    value: "auto-read",
    label: "Auto-read",
    description: "Reads flow freely; mutations and commands need your approval.",
  },
  {
    value: "read-only",
    label: "Read-only",
    description: "Inspection only — mutations and commands are denied outright.",
  },
];

export const POLICY_LABELS: Record<PolicyMode, string> = {
  "ask-all": "Ask all",
  "auto-read": "Auto-read",
  "read-only": "Read-only",
};

export const SUGGESTIONS: readonly Suggestion[] = [
  {
    id: "map",
    label: "Map the workspace",
    prompt: "Explain this workspace layout",
    meta: "Read · architecture scan",
    tone: "cyan",
  },
  {
    id: "edit",
    label: "Draft a precise edit",
    prompt: "Add a helper to src/greeter.py",
    meta: "Write · diff preview",
    tone: "violet",
  },
  {
    id: "run",
    label: "Run a guarded check",
    prompt: "Run the test suite",
    meta: "Command · approval gate",
    tone: "amber",
  },
];

const SAMPLE_DIFF = [
  "--- a/src/greeter.py",
  "+++ b/src/greeter.py",
  "@@ -1,2 +1,5 @@",
  " def greet(name: str) -> str:",
  '-    return f"Hello, {name}!"',
  '+    clean = name.strip() or "there"',
  '+    return f"Hello, {clean}!"',
  "+",
  "+# NOTE: add tests for blank names",
].join("\n");

function approvalOf(
  kind: PendingApproval["kind"],
  summary: string,
  target: string,
  extra: Partial<PendingApproval> = {},
): PendingApproval {
  return {
    id: `demo-${kind}-${Date.now()}-${Math.random().toString(16).slice(2, 6)}`,
    kind,
    summary,
    target,
    ...extra,
  };
}

export function buildDemoReply(
  prompt: string,
  workspaceName: string,
  policy: PolicyMode,
): DemoReply {
  const lower = prompt.toLowerCase();
  const wantsCommand = /\b(run|test|tests|pytest|npm|build|command|execute)\b/.test(lower);
  const wantsWrite = /\b(write|edit|create|add|refactor|rename|update|fix|implement)\b/.test(
    lower,
  );
  const wantsRead = /\b(read|list|show|explain|inspect|find|search|open)\b/.test(lower);

  if (wantsCommand) {
    if (policy === "read-only") {
      return {
        assistant:
          "Read-only policy is active, so commands are denied outright. Switch the **approval policy** in the sidebar to preview the gate.",
      };
    }
    return {
      assistant: "I prepared a command request. It stays frozen here until you approve it.",
      approval: approvalOf("command", "Run command: npm test", "npm", {
        command: ["npm", "test"],
        cwd: ".",
        reason: "Verify the current change set at the approval gate.",
      }),
    };
  }

  if (wantsWrite) {
    if (policy === "read-only") {
      return {
        assistant:
          "Read-only policy is active, so I will not draft a file modification. This is the safe default for inspection-only sessions.",
      };
    }
    return {
      assistant: `I drafted a precise change for **${workspaceName}**. Review the diff, then approve it at the gate.`,
      approval: approvalOf("write", "Write existing file: src/greeter.py", "src/greeter.py", {
        diff: SAMPLE_DIFF,
        reason: "Tighten greeting input handling.",
      }),
    };
  }

  if (wantsRead && policy === "ask-all") {
    return {
      assistant: "Ask-all policy requires confirmation before I inspect files.",
      approval: approvalOf("read", "Read workspace: .", ".", {
        reason: "Inspect the project layout before answering.",
      }),
    };
  }

  if (wantsRead) {
    return {
      assistant: `I would inspect **${workspaceName}** and map its folders, entry points, and tests. The real repo map and tool loop arrive in later backend checkpoints (CP6/CP8).`,
    };
  }

  return {
    assistant: [
      `Local demo turn for **${workspaceName}**.`,
      "This FE0 shell simulates the transcript and approval flow without touching files or the network.",
      'Try a prompt containing "add" for a write approval or "run" for a command approval.',
    ].join("\n\n"),
  };
}
