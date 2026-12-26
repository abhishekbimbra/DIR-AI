import { useCallback, useEffect, useRef, useState } from "react";
import { AmbientField } from "./components/AmbientField";
import { ApprovalPanel } from "./components/ApprovalPanel";
import { BootSequence } from "./components/BootSequence";
import { Composer } from "./components/Composer";
import { Sidebar } from "./components/Sidebar";
import { Transcript } from "./components/Transcript";
import { WelcomeStage } from "./components/WelcomeStage";
import { MoonIcon, SparkIcon, SunIcon } from "./components/Icons";
import {
  BackendClient,
  BackendError,
  userMessageForError,
} from "./lib/backendClient";
import type { PostReadyServerEvent } from "./lib/backendClient";
import { applyTheme, getInitialTheme, persistTheme } from "./lib/theme";
import type { Theme } from "./lib/theme";
import type {
  AppInfo,
  BackendConnection,
  ConnectionStatus,
  Message,
  MessageRole,
  PendingApproval,
  PolicyMode,
  Workspace,
} from "./types";

const BOOT_KEY = "dir-ai:booted";

const STATUS_LABELS: Record<ConnectionStatus, string> = {
  idle: "Session · idle",
  connecting: "Session · connecting",
  ready: "Session · ready",
  error: "Session · offline",
  closed: "Session · closed",
};

function shouldPlayBoot(): boolean {
  if (typeof window === "undefined") {
    return false;
  }
  try {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      return false;
    }
    return window.sessionStorage.getItem(BOOT_KEY) !== "1";
  } catch {
    return false;
  }
}

function randomId(prefix: string): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return `${prefix}-${crypto.randomUUID()}`;
  }
  return `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function makeMessage(role: MessageRole, content: string, id?: string): Message {
  return {
    id: id ?? randomId("msg"),
    role,
    content,
    createdAt: new Date().toISOString(),
  };
}

function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof BackendError) {
    return error.message;
  }
  return fallback;
}

function toPendingApproval(
  event: Extract<PostReadyServerEvent, { type: "approval.request" }>,
): PendingApproval {
  return {
    id: event.request_id,
    kind: event.kind,
    summary: event.summary,
    target: event.target,
    diff: event.diff || undefined,
    command: event.argv && event.argv.length > 0 ? event.argv : undefined,
    cwd: event.cwd ?? undefined,
    timeout: event.timeout ?? undefined,
    reason: event.reason || undefined,
    isNew: event.is_new,
    overwrite: event.overwrite,
    noop: event.noop,
    truncated: event.truncated,
  };
}

export default function App() {
  const [booting, setBooting] = useState(shouldPlayBoot);
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [policyMode, setPolicyMode] = useState<PolicyMode>("auto-read");
  const [messages, setMessages] = useState<Message[]>([]);
  const [approval, setApproval] = useState<PendingApproval | null>(null);
  const [busy, setBusy] = useState(false);
  const [appInfo, setAppInfo] = useState<AppInfo | null>(null);
  const [theme, setTheme] = useState<Theme>(getInitialTheme);
  const [connectionStatus, setConnectionStatus] = useState<ConnectionStatus>("idle");
  const [sessionError, setSessionError] = useState<string | null>(null);

  const clientRef = useRef<BackendClient | null>(null);
  const connectGenerationRef = useRef(0);
  const sendingRef = useRef(false);
  const activeTurnRef = useRef<{ turnId: string; sawError: boolean } | null>(null);
  const approvalsRef = useRef<Map<string, PendingApproval>>(new Map());
  const policyRef = useRef<PolicyMode>(policyMode);
  const decidingRef = useRef<string | null>(null);

  useEffect(() => {
    applyTheme(theme);
  }, [theme]);

  const toggleTheme = useCallback(() => {
    setTheme((current) => {
      const next: Theme = current === "dark" ? "light" : "dark";
      persistTheme(next);
      return next;
    });
  }, []);

  const finishBoot = useCallback(() => {
    try {
      window.sessionStorage.setItem(BOOT_KEY, "1");
    } catch {
      // Storage can be unavailable; the intro still closes.
    }
    setBooting(false);
  }, []);

  useEffect(() => {
    const bridge = window.dirAi;
    if (!bridge) {
      return;
    }
    let active = true;
    bridge
      .getAppInfo()
      .then((info) => {
        if (active) {
          setAppInfo(info);
        }
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    return () => {
      connectGenerationRef.current += 1;
      clientRef.current?.close();
      clientRef.current = null;
    };
  }, []);

  const applyPolicyMode = useCallback((mode: PolicyMode) => {
    policyRef.current = mode;
    setPolicyMode(mode);
  }, []);

  const appendSystem = useCallback((text: string) => {
    setMessages((previous) => [...previous, makeMessage("system", text)]);
  }, []);

  const markStreamingDone = useCallback(() => {
    setMessages((previous) => {
      if (!previous.some((message) => message.streaming)) {
        return previous;
      }
      return previous.map((message) =>
        message.streaming ? { ...message, streaming: false } : message,
      );
    });
  }, []);

  const handleServerEvent = useCallback(
    (event: PostReadyServerEvent) => {
      switch (event.type) {
        case "assistant.delta": {
          setMessages((previous) => {
            const index = previous.findIndex(
              (message) => message.id === event.message_id,
            );
            if (index === -1) {
              return [
                ...previous,
                { ...makeMessage("assistant", event.text, event.message_id), streaming: true },
              ];
            }
            const next = previous.slice();
            next[index] = {
              ...next[index],
              content: next[index].content + event.text,
              streaming: true,
            };
            return next;
          });
          break;
        }
        case "approval.request": {
          const pending = toPendingApproval(event);
          approvalsRef.current.set(pending.id, pending);
          decidingRef.current = null;
          setApproval(pending);
          break;
        }
        case "approval.resolved": {
          const pending = approvalsRef.current.get(event.request_id);
          approvalsRef.current.delete(event.request_id);
          if (decidingRef.current === event.request_id) {
            decidingRef.current = null;
          }
          setApproval((current) =>
            current && current.id === event.request_id ? null : current,
          );
          if (pending) {
            if (event.timed_out) {
              appendSystem(
                `Approval timed out · ${pending.kind} · ${pending.target}. Nothing was changed.`,
              );
            } else if (event.approved) {
              appendSystem(`Approval recorded · ${pending.kind} · ${pending.target}`);
            } else {
              appendSystem(
                `Request denied · ${pending.kind} · ${pending.target}. Nothing was changed.`,
              );
            }
          }
          break;
        }
        case "tool.result": {
          const state = event.ok ? "done" : event.error_code ?? "failed";
          appendSystem(`Tool · ${event.tool} · ${state}`);
          break;
        }
        case "policy.changed": {
          applyPolicyMode(event.mode);
          break;
        }
        case "turn.done": {
          const active = activeTurnRef.current;
          if (event.status === "error" && !active?.sawError) {
            appendSystem(
              `Turn failed · ${event.error ?? "the local backend reported an error."}`,
            );
          } else if (event.status === "cancelled") {
            appendSystem("Turn cancelled · the session stopped before completion.");
          } else if (event.status === "denied" && !active?.sawError) {
            appendSystem("Turn denied · the approval gate blocked the requested action.");
          }
          activeTurnRef.current = null;
          sendingRef.current = false;
          decidingRef.current = null;
          approvalsRef.current.clear();
          setApproval(null);
          markStreamingDone();
          setBusy(false);
          break;
        }
        case "error": {
          const active = activeTurnRef.current;
          if (active && (!event.turn_id || event.turn_id === active.turnId)) {
            active.sawError = true;
            if (event.code === "busy" || event.code === "invalid_turn") {
              // The server rejects these without emitting turn.done, so release
              // the local busy gate instead of leaving the composer locked.
              activeTurnRef.current = null;
              sendingRef.current = false;
              decidingRef.current = null;
              approvalsRef.current.clear();
              setApproval(null);
              markStreamingDone();
              setBusy(false);
            }
          }
          appendSystem(`Session error · ${userMessageForError(event.code, event.message)}`);
          break;
        }
        default:
          break;
      }
    },
    [appendSystem, applyPolicyMode, markStreamingDone],
  );

  const handleDisconnect = useCallback(
    (message: string) => {
      clientRef.current = null;
      activeTurnRef.current = null;
      sendingRef.current = false;
      decidingRef.current = null;
      approvalsRef.current.clear();
      setApproval(null);
      setBusy(false);
      setConnectionStatus("closed");
      setSessionError(message);
      markStreamingDone();
      appendSystem(`Session closed · ${message}`);
    },
    [appendSystem, markStreamingDone],
  );

  const connectSession = useCallback(
    async (target: Workspace, initialMode: PolicyMode) => {
      const generation = connectGenerationRef.current + 1;
      connectGenerationRef.current = generation;

      const previous = clientRef.current;
      clientRef.current = null;
      previous?.close();

      activeTurnRef.current = null;
      sendingRef.current = false;
      decidingRef.current = null;
      approvalsRef.current.clear();
      setApproval(null);
      setBusy(false);
      setSessionError(null);
      setConnectionStatus("connecting");
      applyPolicyMode(initialMode);

      const fail = (message: string) => {
        if (connectGenerationRef.current !== generation) {
          return;
        }
        setConnectionStatus("error");
        setSessionError(message);
        appendSystem(`Session unavailable · ${message}`);
      };

      const bridge = window.dirAi;
      if (!bridge?.getBackendConnection) {
        fail("The desktop bridge is unavailable in this preview window.");
        return;
      }

      let connection: BackendConnection;
      try {
        connection = await bridge.getBackendConnection();
      } catch {
        fail("The local backend could not be started.");
        return;
      }
      if (connectGenerationRef.current !== generation) {
        return;
      }

      const client = new BackendClient({
        onEvent: (event) => {
          if (connectGenerationRef.current === generation) {
            handleServerEvent(event);
          }
        },
        onDisconnect: (message) => {
          if (connectGenerationRef.current === generation) {
            handleDisconnect(message);
          }
        },
      });
      clientRef.current = client;
      try {
        const ready = await client.connect(connection, target.path, initialMode);
        if (connectGenerationRef.current !== generation) {
          client.close();
          return;
        }
        setWorkspace({ path: ready.workspace.path, name: ready.workspace.name });
        applyPolicyMode(ready.mode);
        setConnectionStatus("ready");
        setSessionError(null);
      } catch (error) {
        if (connectGenerationRef.current !== generation) {
          return;
        }
        if (clientRef.current === client) {
          clientRef.current = null;
        }
        client.close();
        fail(errorMessage(error, "Could not start the local session."));
      }
    },
    [appendSystem, applyPolicyMode, handleDisconnect, handleServerEvent],
  );

  const pickWorkspace = useCallback(async () => {
    const bridge = window.dirAi;
    if (!bridge) {
      const preview: Workspace = {
        name: "browser-preview",
        path: "Open the Electron shell to use the native folder picker",
      };
      setWorkspace(preview);
      await connectSession(preview, policyRef.current);
      return;
    }
    try {
      const selected = await bridge.selectWorkspace();
      if (!selected) {
        return;
      }
      setWorkspace(selected);
      await connectSession(selected, policyRef.current);
    } catch (error) {
      appendSystem(
        `Folder picker unavailable · ${errorMessage(error, "the dialog could not open.")}`,
      );
    }
  }, [appendSystem, connectSession]);

  const reconnect = useCallback(() => {
    if (!workspace) {
      return;
    }
    void connectSession(workspace, policyRef.current);
  }, [connectSession, workspace]);

  const handlePolicyChange = useCallback(
    (mode: PolicyMode) => {
      const client = clientRef.current;
      if (client && connectionStatus === "ready") {
        try {
          client.setPolicy(mode);
        } catch (error) {
          appendSystem(
            `Policy change failed · ${errorMessage(error, "the local session is unavailable.")}`,
          );
        }
        return;
      }
      applyPolicyMode(mode);
    },
    [appendSystem, applyPolicyMode, connectionStatus],
  );

  const send = useCallback(
    async (text: string) => {
      const prompt = text.trim();
      if (!prompt || busy || approval || sendingRef.current) {
        return;
      }
      const client = clientRef.current;
      if (!client || connectionStatus !== "ready" || !workspace) {
        appendSystem("Choose a workspace to start a local session.");
        return;
      }
      const turnId = randomId("turn");
      sendingRef.current = true;
      activeTurnRef.current = { turnId, sawError: false };
      setMessages((previous) => [...previous, makeMessage("user", prompt)]);
      setBusy(true);
      try {
        client.sendChat(turnId, prompt);
      } catch (error) {
        activeTurnRef.current = null;
        sendingRef.current = false;
        setBusy(false);
        appendSystem(
          `Could not send turn · ${errorMessage(error, "the local session is unavailable.")}`,
        );
      }
    },
    [appendSystem, approval, busy, connectionStatus, workspace],
  );

  const resolveApproval = useCallback(
    (approved: boolean) => {
      const client = clientRef.current;
      if (!approval || !client || decidingRef.current === approval.id) {
        return;
      }
      decidingRef.current = approval.id;
      try {
        client.sendApprovalDecision(approval.id, approved);
      } catch (error) {
        decidingRef.current = null;
        appendSystem(
          `Decision not sent · ${errorMessage(error, "the local session is unavailable.")}`,
        );
      }
    },
    [appendSystem, approval],
  );

  const handlePickWorkspace = useCallback(() => {
    void pickWorkspace();
  }, [pickWorkspace]);

  const handleReconnect = useCallback(() => {
    reconnect();
  }, [reconnect]);

  const handleSend = useCallback(
    (text: string) => {
      void send(text);
    },
    [send],
  );

  const handleApprove = useCallback(() => resolveApproval(true), [resolveApproval]);
  const handleDeny = useCallback(() => resolveApproval(false), [resolveApproval]);

  const showWelcome = messages.length === 0;
  const sessionReady = connectionStatus === "ready";
  const composerDisabled = approval !== null || !sessionReady || !workspace;
  const composerPlaceholder = approval
    ? "Resolve the pending request to continue…"
    : !workspace
      ? "Choose a workspace to start a local session…"
      : connectionStatus === "connecting"
        ? "Connecting to the local session…"
        : !sessionReady
          ? "Session offline — reconnect to continue…"
          : "Ask DIR-AI to inspect, edit, or run something…";

  return (
    <>
      <AmbientField />
      <div className={`app-shell ${booting ? "is-booting" : "is-ready"}`}>
        <Sidebar
          workspace={workspace}
          policyMode={policyMode}
          appInfo={appInfo}
          connectionStatus={connectionStatus}
          sessionError={sessionError}
          onPolicyChange={handlePolicyChange}
          onPickWorkspace={handlePickWorkspace}
        />

        <main className="main-panel">
          <header className="topbar">
            <div className="topbar-heading">
              <span className="topbar-index" aria-hidden="true">
                01
              </span>
              <div>
                <p className="eyebrow">Active session</p>
                <h2>{workspace ? workspace.name : "Unbound workspace"}</h2>
              </div>
            </div>
            <div className="topbar-badges">
              <span className="topbar-badge">
                <span className="badge-dot" aria-hidden="true" />
                Sandbox · locked
              </span>
              <span className={`topbar-badge badge-status badge-${connectionStatus}`}>
                <SparkIcon />
                {STATUS_LABELS[connectionStatus]}
              </span>
              {workspace && (connectionStatus === "error" || connectionStatus === "closed") ? (
                <button
                  type="button"
                  className="topbar-retry"
                  onClick={handleReconnect}
                >
                  Reconnect
                </button>
              ) : null}
              <button
                type="button"
                role="switch"
                aria-checked={theme === "dark"}
                aria-label="Dark mode"
                title={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
                className="theme-toggle"
                onClick={toggleTheme}
              >
                <span className="theme-toggle-thumb" aria-hidden="true" />
                <span className="theme-toggle-icon theme-toggle-sun" aria-hidden="true">
                  <SunIcon />
                </span>
                <span className="theme-toggle-icon theme-toggle-moon" aria-hidden="true">
                  <MoonIcon />
                </span>
              </button>
            </div>
          </header>

          <div className="workspace-layout">
            <section className="chat-panel" aria-label="Conversation">
              {showWelcome ? (
                <WelcomeStage
                  workspace={workspace}
                  policyMode={policyMode}
                  disabled={busy || !sessionReady}
                  onSuggestion={handleSend}
                />
              ) : (
                <Transcript messages={messages} busy={busy} />
              )}
              <Composer
                disabled={composerDisabled}
                busy={busy}
                placeholder={composerPlaceholder}
                onSend={handleSend}
              />
            </section>

            <ApprovalPanel
              approval={approval}
              policyMode={policyMode}
              onApprove={handleApprove}
              onDeny={handleDeny}
            />
          </div>
        </main>
      </div>

      {booting ? <BootSequence onDone={finishBoot} /> : null}
    </>
  );
}
