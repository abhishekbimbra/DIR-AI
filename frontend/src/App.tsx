import { useEffect, useState } from "react";
import { ApprovalPanel } from "./components/ApprovalPanel";
import { Composer } from "./components/Composer";
import { Sidebar } from "./components/Sidebar";
import { Transcript } from "./components/Transcript";
import { buildDemoReply } from "./lib/demoBackend";
import type { AppInfo, Message, MessageRole, PendingApproval, PolicyMode, Workspace } from "./types";

function makeMessage(role: MessageRole, content: string): Message {
  const id =
    typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : `msg-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return { id, role, content, createdAt: new Date().toISOString() };
}

const WELCOME = makeMessage(
  "assistant",
  [
    "DIR-AI desktop shell is ready.",
    "This FE0 build runs a local demo transcript so the chat, policy selector, and approval queue can be exercised on Windows without a backend.",
    'Try "Add a helper to src/greeter.py" or "Run the test suite".',
  ].join("\n\n"),
);

export default function App() {
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [policyMode, setPolicyMode] = useState<PolicyMode>("auto-read");
  const [messages, setMessages] = useState<Message[]>(() => [WELCOME]);
  const [approval, setApproval] = useState<PendingApproval | null>(null);
  const [busy, setBusy] = useState(false);
  const [appInfo, setAppInfo] = useState<AppInfo | null>(null);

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

  async function pickWorkspace() {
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
        setMessages((previous) => [
          ...previous,
          makeMessage("system", `Workspace selected: ${selected.path}`),
        ]);
      }
    } catch (error) {
      setMessages((previous) => [
        ...previous,
        makeMessage("system", `Could not open the folder picker: ${String(error)}`),
      ]);
    }
  }

  async function send(text: string) {
    if (!text || busy || approval) {
      return;
    }
    setMessages((previous) => [...previous, makeMessage("user", text)]);
    setBusy(true);
    await new Promise((resolve) => {
      window.setTimeout(resolve, 320);
    });
    const reply = buildDemoReply(text, workspace?.name ?? "this workspace", policyMode);
    setMessages((previous) => [...previous, makeMessage("assistant", reply.assistant)]);
    setApproval(reply.approval ?? null);
    setBusy(false);
  }

  function resolveApproval(approved: boolean) {
    if (!approval) {
      return;
    }
    const outcome = approved
      ? `Approved ${approval.kind} request for ${approval.target}. The demo backend does not modify files.`
      : `Denied ${approval.kind} request for ${approval.target}. Nothing was changed.`;
    setMessages((previous) => [...previous, makeMessage("system", outcome)]);
    setApproval(null);
  }

  return (
    <div className="app-shell">
      <Sidebar
        workspace={workspace}
        policyMode={policyMode}
        appInfo={appInfo}
        onPolicyChange={setPolicyMode}
        onPickWorkspace={() => void pickWorkspace()}
      />

      <main className="main-panel">
        <header className="topbar">
          <div>
            <p className="eyebrow">Session</p>
            <h2>{workspace ? workspace.name : "Untitled workspace"}</h2>
          </div>
          <div className="topbar-badges">
            <span className="topbar-badge">
              <span className="badge-dot" aria-hidden="true" />
              Local sandbox
            </span>
            <span className="topbar-badge badge-demo">Demo backend</span>
          </div>
        </header>

        <div className="workspace-layout">
          <section className="chat-panel" aria-label="Conversation">
            <Transcript messages={messages} busy={busy} />
            <Composer
              disabled={approval !== null}
              busy={busy}
              onSend={(text) => void send(text)}
              onSuggestion={(text) => void send(text)}
              showSuggestions={messages.length <= 1 && !approval}
            />
          </section>

          <ApprovalPanel
            approval={approval}
            policyMode={policyMode}
            onApprove={() => resolveApproval(true)}
            onDeny={() => resolveApproval(false)}
          />
        </div>
      </main>
    </div>
  );
}
