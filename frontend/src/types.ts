export type PolicyMode = "ask-all" | "auto-read" | "read-only";

export interface Workspace {
  path: string;
  name: string;
}

export interface AppInfo {
  platform: string;
  version: string;
  electron: string;
  chrome: string;
  isPackaged: boolean;
}

export type MessageRole = "user" | "assistant" | "system";

export interface Message {
  id: string;
  role: MessageRole;
  content: string;
  createdAt: string;
}

export type ApprovalKind = "read" | "write" | "edit" | "command";

export interface PendingApproval {
  id: string;
  kind: ApprovalKind;
  summary: string;
  target: string;
  diff?: string;
  command?: string[];
  cwd?: string;
  reason?: string;
  isNew?: boolean;
}

export type SuggestionTone = "cyan" | "violet" | "amber";

export interface Suggestion {
  id: string;
  label: string;
  prompt: string;
  meta: string;
  tone: SuggestionTone;
}

export interface DemoReply {
  assistant: string;
  approval?: PendingApproval;
}

export interface DirAiBridge {
  platform: string;
  selectWorkspace: () => Promise<Workspace | null>;
  getAppInfo: () => Promise<AppInfo>;
}
