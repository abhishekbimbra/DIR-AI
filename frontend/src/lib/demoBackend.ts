import type { DemoReply, PendingApproval, PolicyMode } from "../types";

export const POLICY_OPTIONS: ReadonlyArray<{
  value: PolicyMode;
  label: string;
  description: string;
}> = [
  {
    value: "ask-all",
    label: "Ask all",
    description: "Prompt for reads, writes, edits, and commands.",
  },
  {
    value: "auto-read",
    label: "Auto-read",
    description: "Reads are free; writes, edits, and commands need approval.",
  },
  {
    value: "read-only",
    label: "Read-only",
    description: "Deny every mutation without prompting.",
  },
];

export const SUGGESTIONS: readonly string[] = [
  "Explain this workspace layout",
  "Add a helper to src/greeter.py",
  "Run the test suite",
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
          "Read-only policy is active, so I cannot run commands in this session. Switch the policy in the sidebar to preview approval.",
      };
    }
    return {
      assistant: "I prepared a command request. It will not run until you approve it.",
      approval: approvalOf("command", "Run command: npm test", "npm", {
        command: ["npm", "test"],
        cwd: ".",
        reason: "Verify the current change set",
      }),
    };
  }

  if (wantsWrite) {
    if (policy === "read-only") {
      return {
        assistant:
          "Read-only policy is active, so I will not request or apply a file modification. This is the safe default for inspection-only sessions.",
      };
    }
    return {
      assistant: `I drafted a change for ${workspaceName}. Review the diff and approve it to apply it.`,
      approval: approvalOf("write", "Write existing file: src/greeter.py", "src/greeter.py", {
        diff: SAMPLE_DIFF,
        reason: "Tighten greeting input handling",
      }),
    };
  }

  if (wantsRead && policy === "ask-all") {
    return {
      assistant: "Ask-all policy requires confirmation before I inspect files.",
      approval: approvalOf("read", "Read workspace: .", ".", {
        reason: "Inspect the project layout",
      }),
    };
  }

  if (wantsRead) {
    return {
      assistant: `I would inspect ${workspaceName} and summarize its structure. The real repo-map and tool loop arrive in later backend checkpoints (CP6/CP8).`,
    };
  }

  return {
    assistant: [
      `Local demo turn for “${workspaceName}”.`,
      "This FE0 shell simulates the transcript and approval flow without touching the network.",
      'Try a prompt containing "add" for a write approval or "run" for a command approval.',
    ].join("\n\n"),
  };
}
