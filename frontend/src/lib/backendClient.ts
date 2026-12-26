import type { ApprovalKind, BackendConnection, PolicyMode } from "../types";

/** Wire event payloads from `docs/PROTOCOL.md` (protocol v1). */
export interface SessionReadyEvent {
  type: "session.ready";
  session_id: string;
  workspace: { path: string; name: string };
  mode: PolicyMode;
}

export interface AssistantDeltaEvent {
  type: "assistant.delta";
  turn_id: string;
  message_id: string;
  text: string;
}

export interface ApprovalRequestEvent {
  type: "approval.request";
  request_id: string;
  kind: ApprovalKind;
  summary: string;
  target: string;
  diff?: string;
  is_new?: boolean;
  overwrite?: boolean;
  noop?: boolean;
  truncated?: boolean;
  argv?: string[] | null;
  cwd?: string | null;
  timeout?: number | null;
  reason?: string;
}

export interface ApprovalResolvedEvent {
  type: "approval.resolved";
  request_id: string;
  approved: boolean;
  note?: string;
  timed_out?: boolean;
}

export interface ToolResultEvent {
  type: "tool.result";
  turn_id: string;
  call_id: string;
  tool: string;
  ok: boolean;
  output: string;
  error_code?: string | null;
  truncated?: boolean;
}

export interface PolicyChangedEvent {
  type: "policy.changed";
  mode: PolicyMode;
}

export type TurnStatus = "completed" | "denied" | "error" | "cancelled";

export interface TurnDoneEvent {
  type: "turn.done";
  turn_id: string;
  message_id?: string | null;
  status: TurnStatus;
  error?: string | null;
}

export interface ErrorEvent {
  type: "error";
  code: string;
  message: string;
  turn_id?: string | null;
  request_id?: string | null;
}

export type ServerEvent =
  | SessionReadyEvent
  | AssistantDeltaEvent
  | ApprovalRequestEvent
  | ApprovalResolvedEvent
  | ToolResultEvent
  | PolicyChangedEvent
  | TurnDoneEvent
  | ErrorEvent;

export type PostReadyServerEvent = Exclude<ServerEvent, SessionReadyEvent>;

export class BackendError extends Error {
  readonly code: string;

  constructor(code: string, message: string) {
    super(message);
    this.name = "BackendError";
    this.code = code;
  }
}

const POLICY_MODES: ReadonlySet<string> = new Set(["ask-all", "auto-read", "read-only"]);
const APPROVAL_KINDS: ReadonlySet<string> = new Set(["read", "write", "edit", "command"]);
const TURN_STATUSES: ReadonlySet<string> = new Set([
  "completed",
  "denied",
  "error",
  "cancelled",
]);

const SAFE_ERROR_MESSAGES: Record<string, string> = {
  auth_failed: "The local session rejected its launch token.",
  protocol_version: "The local backend speaks an unsupported protocol version.",
  session_required: "The local session was not started.",
  already_started: "The local session is already running.",
  invalid_message: "The local backend could not read that request.",
  invalid_workspace: "The workspace folder could not be opened.",
  invalid_turn: "That turn could not be started.",
  busy: "A turn is already running in this session.",
  max_iterations: "The agent reached its iteration limit.",
  internal_error: "The local backend hit an internal error.",
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isString(value: unknown): value is string {
  return typeof value === "string";
}

function isOptionalString(value: unknown): value is string | null | undefined {
  return value === undefined || value === null || typeof value === "string";
}

function isPolicyMode(value: unknown): value is PolicyMode {
  return typeof value === "string" && POLICY_MODES.has(value);
}

function parseServerEvent(value: unknown): ServerEvent | null {
  if (!isRecord(value) || value.protocol !== 1 || !isString(value.type)) {
    return null;
  }
  switch (value.type) {
    case "session.ready": {
      const workspace = value.workspace;
      if (
        !isString(value.session_id) ||
        !isRecord(workspace) ||
        !isString(workspace.path) ||
        !isString(workspace.name) ||
        !isPolicyMode(value.mode)
      ) {
        return null;
      }
      return {
        type: "session.ready",
        session_id: value.session_id,
        workspace: { path: workspace.path, name: workspace.name },
        mode: value.mode,
      };
    }
    case "assistant.delta":
      if (
        !isString(value.turn_id) ||
        !isString(value.message_id) ||
        !isString(value.text)
      ) {
        return null;
      }
      return {
        type: "assistant.delta",
        turn_id: value.turn_id,
        message_id: value.message_id,
        text: value.text,
      };
    case "approval.request": {
      if (
        !isString(value.request_id) ||
        typeof value.kind !== "string" ||
        !APPROVAL_KINDS.has(value.kind) ||
        !isString(value.summary) ||
        !isString(value.target)
      ) {
        return null;
      }
      return {
        type: "approval.request",
        request_id: value.request_id,
        kind: value.kind as ApprovalKind,
        summary: value.summary,
        target: value.target,
        diff: isString(value.diff) ? value.diff : undefined,
        is_new: value.is_new === true,
        overwrite: value.overwrite === true,
        noop: value.noop === true,
        truncated: value.truncated === true,
        argv: Array.isArray(value.argv)
          ? value.argv.filter((item): item is string => isString(item))
          : null,
        cwd: isString(value.cwd) ? value.cwd : null,
        timeout: typeof value.timeout === "number" ? value.timeout : null,
        reason: isString(value.reason) ? value.reason : "",
      };
    }
    case "approval.resolved":
      if (!isString(value.request_id) || typeof value.approved !== "boolean") {
        return null;
      }
      return {
        type: "approval.resolved",
        request_id: value.request_id,
        approved: value.approved,
        note: isString(value.note) ? value.note : "",
        timed_out: value.timed_out === true,
      };
    case "tool.result":
      if (
        !isString(value.turn_id) ||
        !isString(value.call_id) ||
        !isString(value.tool) ||
        typeof value.ok !== "boolean" ||
        !isString(value.output)
      ) {
        return null;
      }
      return {
        type: "tool.result",
        turn_id: value.turn_id,
        call_id: value.call_id,
        tool: value.tool,
        ok: value.ok,
        output: value.output,
        error_code: isString(value.error_code) ? value.error_code : null,
        truncated: value.truncated === true,
      };
    case "policy.changed":
      if (!isPolicyMode(value.mode)) {
        return null;
      }
      return { type: "policy.changed", mode: value.mode };
    case "turn.done":
      if (
        !isString(value.turn_id) ||
        typeof value.status !== "string" ||
        !TURN_STATUSES.has(value.status)
      ) {
        return null;
      }
      return {
        type: "turn.done",
        turn_id: value.turn_id,
        message_id: isOptionalString(value.message_id) ? value.message_id : null,
        status: value.status as TurnStatus,
        error: isOptionalString(value.error) ? value.error : null,
      };
    case "error":
      if (!isString(value.code) || !isString(value.message)) {
        return null;
      }
      return {
        type: "error",
        code: value.code,
        message: value.message,
        turn_id: isOptionalString(value.turn_id) ? value.turn_id : null,
        request_id: isOptionalString(value.request_id) ? value.request_id : null,
      };
    default:
      return null;
  }
}

export function userMessageForError(code: string, message = ""): string {
  const safe = SAFE_ERROR_MESSAGES[code];
  if (safe) {
    return safe;
  }
  const trimmed = message.trim();
  if (!trimmed) {
    return "The local session reported an error.";
  }
  return trimmed.length > 240 ? `${trimmed.slice(0, 240)}…` : trimmed;
}

function closeMessage(code: number): string {
  switch (code) {
    case 1000:
      return "The local session closed.";
    case 4401:
      return "Session authentication failed.";
    case 4408:
      return "The local backend did not respond in time.";
    case 1011:
      return "The local backend stopped unexpectedly.";
    default:
      return "Connection to the local backend was lost.";
  }
}

export interface BackendClientHandlers {
  onEvent: (event: PostReadyServerEvent) => void;
  onDisconnect: (message: string) => void;
}

/**
 * Authenticated loopback WebSocket client for protocol v1.
 *
 * The launch token is sent once in `session.start` and is never echoed into
 * DOM text, errors, or logs.
 */
export class BackendClient {
  private readonly handlers: BackendClientHandlers;
  private socket: WebSocket | null = null;
  private ready = false;
  private closing = false;
  private readyResolve: ((event: SessionReadyEvent) => void) | null = null;
  private readyReject: ((error: BackendError) => void) | null = null;
  private handshakeTimer: ReturnType<typeof setTimeout> | null = null;

  constructor(handlers: BackendClientHandlers) {
    this.handlers = handlers;
  }

  connect(
    connection: BackendConnection,
    workspacePath: string,
    mode: PolicyMode,
    timeoutMs = 15_000,
  ): Promise<SessionReadyEvent> {
    if (this.socket !== null) {
      return Promise.reject(
        new BackendError("already_connecting", "This client already has a connection."),
      );
    }
    return new Promise<SessionReadyEvent>((resolve, reject) => {
      this.readyResolve = resolve;
      this.readyReject = reject;

      let socket: WebSocket;
      try {
        socket = new WebSocket(connection.url);
      } catch {
        this.failHandshake(
          new BackendError("connection_failed", "Could not open the local session."),
        );
        return;
      }
      this.socket = socket;

      this.handshakeTimer = setTimeout(() => {
        this.handshakeTimer = null;
        this.failHandshake(
          new BackendError(
            "handshake_timeout",
            "The local backend did not respond in time.",
          ),
        );
        this.closeSocket(1000, "handshake timeout");
      }, timeoutMs);

      socket.addEventListener("open", () => {
        if (this.closing) {
          return;
        }
        try {
          socket.send(
            JSON.stringify({
              type: "session.start",
              protocol: 1,
              token: connection.token,
              workspace: workspacePath,
              mode,
            }),
          );
        } catch {
          this.failHandshake(
            new BackendError("connection_failed", "Could not start the local session."),
          );
          this.closeSocket(1000, "send failed");
        }
      });

      socket.addEventListener("message", (event: MessageEvent<unknown>) => {
        if (typeof event.data !== "string") {
          return;
        }
        let parsed: unknown;
        try {
          parsed = JSON.parse(event.data);
        } catch {
          return;
        }
        const serverEvent = parseServerEvent(parsed);
        if (!serverEvent) {
          return;
        }
        if (!this.ready) {
          if (serverEvent.type === "session.ready") {
            this.ready = true;
            this.clearHandshakeTimer();
            const resolveReady = this.readyResolve;
            this.readyResolve = null;
            this.readyReject = null;
            resolveReady?.(serverEvent);
          } else if (serverEvent.type === "error") {
            const error = new BackendError(
              serverEvent.code,
              userMessageForError(serverEvent.code, serverEvent.message),
            );
            this.closing = true;
            this.failHandshake(error);
          }
          return;
        }
        if (serverEvent.type === "session.ready") {
          return;
        }
        this.handlers.onEvent(serverEvent);
      });

      socket.addEventListener("error", () => {
        if (!this.ready) {
          this.failHandshake(
            new BackendError("connection_failed", "Could not connect to the local backend."),
          );
        }
      });

      socket.addEventListener("close", (event: CloseEvent) => {
        this.clearHandshakeTimer();
        const wasReady = this.ready;
        this.ready = false;
        this.socket = null;
        if (!wasReady) {
          this.failHandshake(
            new BackendError("connection_closed", closeMessage(event.code)),
          );
          return;
        }
        if (!this.closing) {
          this.handlers.onDisconnect(closeMessage(event.code));
        }
      });
    });
  }

  sendChat(turnId: string, text: string): void {
    this.send({ type: "chat.send", protocol: 1, turn_id: turnId, text });
  }

  sendApprovalDecision(requestId: string, approved: boolean, note = ""): void {
    this.send({
      type: "approval.decision",
      protocol: 1,
      request_id: requestId,
      approved,
      note,
    });
  }

  setPolicy(mode: PolicyMode): void {
    this.send({ type: "policy.set", protocol: 1, mode });
  }

  close(): void {
    this.closing = true;
    this.ready = false;
    this.clearHandshakeTimer();
    const reject = this.readyReject;
    this.readyResolve = null;
    this.readyReject = null;
    reject?.(new BackendError("session_closed", "The local session was closed."));
    const socket = this.socket;
    this.socket = null;
    if (socket) {
      try {
        if (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING) {
          socket.close(1000, "client closing");
        }
      } catch {
        // The socket may already be gone; there is nothing else to clean up.
      }
    }
  }

  private send(payload: Record<string, unknown>): void {
    const socket = this.socket;
    if (!this.ready || !socket || socket.readyState !== WebSocket.OPEN) {
      throw new BackendError("not_connected", "The local session is not connected.");
    }
    try {
      socket.send(JSON.stringify(payload));
    } catch {
      throw new BackendError("send_failed", "Could not send the request to the local backend.");
    }
  }

  private closeSocket(code: number, reason: string): void {
    const socket = this.socket;
    if (!socket) {
      return;
    }
    try {
      socket.close(code, reason);
    } catch {
      // Closing an already-closed socket is harmless.
    }
  }

  private failHandshake(error: BackendError): void {
    const reject = this.readyReject;
    this.readyResolve = null;
    this.readyReject = null;
    reject?.(error);
  }

  private clearHandshakeTimer(): void {
    if (this.handshakeTimer !== null) {
      clearTimeout(this.handshakeTimer);
      this.handshakeTimer = null;
    }
  }
}
