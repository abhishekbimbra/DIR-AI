import type { PolicyMode, Suggestion } from "../types";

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
