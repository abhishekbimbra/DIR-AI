import { useCallback, useEffect, useRef, useState } from "react";
import { AmbientField } from "./components/AmbientField";
import { ApprovalPanel } from "./components/ApprovalPanel";
import { BootSequence } from "./components/BootSequence";
import { Composer } from "./components/Composer";
import { Sidebar } from "./components/Sidebar";
import { Transcript } from "./components/Transcript";
import { WelcomeStage } from "./components/WelcomeStage";
import { MoonIcon, SparkIcon, SunIcon } from "./components/Icons";
import { buildDemoReply } from "./lib/demoBackend";
import { applyTheme, getInitialTheme, persistTheme } from "./lib/theme";
import type { Theme } from "./lib/theme";
import type { AppInfo, Message, MessageRole, PendingApproval, PolicyMode, Workspace } from "./types";

const BOOT_KEY = "dir-ai:booted";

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

function makeMessage(role: MessageRole, content: string): Message {
  const id =
    typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : `msg-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return { id, role, content, createdAt: new Date().toISOString() };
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
  const sendingRef = useRef(false);
  const replyTimerRef = useRef<number | null>(null);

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
      if (replyTimerRef.current !== null) {
        window.clearTimeout(replyTimerRef.current);
      }
    };
  }, []);

  const pickWorkspace = useCallback(async () => {
    const bridge = window.dirAi;
    if (!bridge) {
      setWorkspace({
        name: "browser-preview",
        path: "Open the Electron shell to use the native folder picker",
      });
      return;
    }
    try {
      const selected = await bridge.selectWorkspace();
      if (selected) {
        setWorkspace(selected);
        setMessages((previous) =>
          previous.length > 0
            ? [...previous, makeMessage("system", `Workspace bound · ${selected.path}`)]
            : previous,
        );
      }
    } catch (error) {
      setMessages((previous) => [
        ...previous,
        makeMessage("system", `Folder picker unavailable · ${String(error)}`),
      ]);
    }
  }, []);

  const send = useCallback(
    async (text: string) => {
      const prompt = text.trim();
      if (!prompt || busy || approval || sendingRef.current) {
        return;
      }
      sendingRef.current = true;
      setMessages((previous) => [...previous, makeMessage("user", prompt)]);
      setBusy(true);
      await new Promise<void>((resolve) => {
        replyTimerRef.current = window.setTimeout(() => {
          replyTimerRef.current = null;
          resolve();
        }, 520);
      });
      const reply = buildDemoReply(prompt, workspace?.name ?? "this workspace", policyMode);
      setMessages((previous) => [...previous, makeMessage("assistant", reply.assistant)]);
      setApproval(reply.approval ?? null);
      setBusy(false);
      sendingRef.current = false;
    },
    [approval, busy, policyMode, workspace],
  );

  const resolveApproval = useCallback(
    (approved: boolean) => {
      if (!approval) {
        return;
      }
      const outcome = approved
        ? `Approval recorded · ${approval.kind} · ${approval.target}. Demo mode does not modify files.`
        : `Request denied · ${approval.kind} · ${approval.target}. Nothing was changed.`;
      setMessages((previous) => [...previous, makeMessage("system", outcome)]);
      setApproval(null);
    },
    [approval],
  );

  const handlePickWorkspace = useCallback(() => {
    void pickWorkspace();
  }, [pickWorkspace]);

  const handleSend = useCallback(
    (text: string) => {
      void send(text);
    },
    [send],
  );

  const handleApprove = useCallback(() => resolveApproval(true), [resolveApproval]);
  const handleDeny = useCallback(() => resolveApproval(false), [resolveApproval]);

  const showWelcome = messages.length === 0;

  return (
    <>
      <AmbientField />
      <div className={`app-shell ${booting ? "is-booting" : "is-ready"}`}>
        <Sidebar
          workspace={workspace}
          policyMode={policyMode}
          appInfo={appInfo}
          onPolicyChange={setPolicyMode}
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
              <span className="topbar-badge badge-demo">
                <SparkIcon />
                Demo channel
              </span>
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
                  disabled={busy}
                  onSuggestion={handleSend}
                />
              ) : (
                <Transcript messages={messages} busy={busy} />
              )}
              <Composer
                disabled={approval !== null}
                busy={busy}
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
