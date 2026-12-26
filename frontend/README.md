# DIR-AI desktop frontend

Electron + React + TypeScript desktop shell for the DIR-AI local coding agent,
connected to the CP9 Python WebSocket backend over loopback.

## Scripts

Run from `frontend/`:

| Command | Purpose |
| --- | --- |
| `npm install` | Install dependencies (Node 20+; lockfile committed) |
| `npm run dev` | Vite dev server on `127.0.0.1:5173` + Electron window with the local backend |
| `npm run build` | TypeScript typecheck + Vite production bundle in `dist/` |
| `npm run start` | Launch Electron against the built `dist/` bundle |
| `npm run typecheck` | TypeScript check only |
| `npm run preview` | Browser-only Vite preview (no `window.dirAi` bridge and no backend) |
| `npm run test:e2e` | Playwright browser suite against a production preview and real fake-LLM backends |
| `npm run test:electron` | Build, then run the real Electron smoke test against the local backend |

The Playwright suites need the Python backend environment from the repository
root (`.venv` with project dependencies installed) and, for the browser suite,
Chromium once per machine: `npx playwright install chromium` from `frontend/`.

## How the app connects

- **Electron main owns the backend process.** On the first
  `window.dirAi.getBackendConnection()` call, `electron/main.cjs` generates a
  fresh 24-byte hex token, spawns `<python> -m dir_ai.server --port 0` with
  `--fake-llm` by default, and passes the token only through the child's
  `DIRAI_AUTH_TOKEN` environment variable. It parses the server's
  `[DIR-AI] Listening on ws://127.0.0.1:<port>` line (15 s startup timeout) and
  returns `{ url, token }` to the trusted renderer frame.
- **Python resolution** checks `DIRAI_PYTHON`, then the repository `.venv`
  (`Scripts/python.exe` on Windows, `bin/python` elsewhere), then `python` /
  `python3` on `PATH`. Set `DIRAI_BACKEND_REAL=1` to omit `--fake-llm`; in that
  case provider configuration comes from the repository environment and is
  never passed to the renderer.
- **Backend lifecycle.** On Windows the child process tree is stopped with
  `taskkill /T /F`; elsewhere `child.kill()` is used. `before-quit` stops the
  backend. If the child exits, the cached connection is cleared so the next
  connection request respawns it and the UI can reconnect.
- **Renderer protocol client.** `src/lib/backendClient.ts` opens the loopback
  WebSocket, sends `session.start` once with the launch token, validates every
  server event against protocol v1 (`protocol: 1`), and maps backend error codes
  and close codes to safe user-facing text. The token is never logged, rendered,
  or included in errors and DOM text.
- **Session UI.** Once a workspace is selected the app binds a session, streams
  `assistant.delta` chunks into the transcript, shows `approval.request` cards
  and resolves them with `approval.decision`, records `tool.result` and
  `turn.done` lines, applies live `policy.set` / `policy.changed` updates, and
  offers Reconnect after startup or connection failures. The composer is gated
  until the session is ready and while a turn or approval decision is pending.
  A browser-only preview with no `window.dirAi` bridge stays offline.
- **No external keys are needed for local development.** The default fake LLM
  path is deterministic and never touches provider APIs or the internet.

## Security and privacy

- Secure Electron shell: `contextIsolation: true`, `nodeIntegration: false`,
  `sandbox: true`, navigation and popup windows denied, strict production CSP
  (`script-src 'self'`; loopback WebSocket `connect-src` allowed; dev-only
  relaxation for the React refresh preamble).
- Preload exposes only `window.dirAi`: `selectWorkspace`, `getAppInfo`, and
  `getBackendConnection` via `contextBridge`.
- Every IPC handler rejects calls whose `senderFrame.url` is not the trusted
  dev server URL or the packaged `dist/index.html` file URL.
- Secrets (launch token, provider keys) never appear in events, errors, logs, or
  the DOM. Backend stderr retained for startup errors is redacted of the token.

## What works now

- Native folder picker and workspace binding through the real server handshake.
- Streaming assistant replies with a completion caret, pending/thinking state,
  and disabled composer while a turn is active.
- Three approval policy modes mapped to backend semantics: `ask-all`,
  `auto-read`, `read-only`; changes apply through `policy.set`.
- Approval queue panel with kind chips (`read` / `write` / `edit` / `command`),
  diff highlighting, command argv/cwd metadata, approve/deny actions, and
  timeout/denial system notes.
- Tool results and turn outcomes are summarized in the transcript; connection
  errors and close codes produce safe messages and a reconnect action.
- "Warm drafting paper" visual direction: ink on warm off-white, hairline rules,
  generous negative space, a single vermilion accent, and a dark diff well as
  the one high-contrast focal point. Fonts are bundled offline through
  Fontsource: Instrument Serif for display, Instrument Sans for UI, and Geist
  Mono for technical metadata.
- Visible frosted glass: drifting vermilion, glacier, gold, and mint light
  washes sit behind translucent, saturated, blurred glass surfaces (sidebar, top
  bar, prompt deck, composer, dial core, approval cards, and message bubbles)
  with crisp specular edges and soft inner highlights.
- Light and dark themes with a glass switch in the top bar. The choice is saved
  in `localStorage` (`dir-ai:theme`); first launch follows the OS colour scheme.
  The Electron window background also matches the OS theme while loading.
- Quiet motion and micro-interactions: a skippable editorial boot reveal, a
  pointer-following paper lamp, a slowly orbiting dial, staggered message and
  approval-card entrances, and tactile hover/press/focus states. Motion uses
  transform/opacity and is disabled under `prefers-reduced-motion`.
- Keyboard polish: `Ctrl/Cmd+K` focuses the composer; policy radios support
  arrow-key navigation; the transcript is a polite log region.
- Playwright browser coverage (`tests/app.spec.ts`, 20 tests): boot and
  reduced-motion behavior, workspace binding and streaming, offline failure and
  reconnect, the approval gate including diff/command/read-only/ask-all flows,
  live policy changes with a pending approval, theme switching/persistence/OS
  preference, blur presence, and overflow checks from desktop to minimum window
  sizes. Each test runs its own real `--fake-llm` backend process and temp
  workspace; a same-shape `window.dirAi` bridge is injected only because the
  browser preview has no preload.
- Electron coverage (`tests-electron/electron.spec.ts`): launches the real
  Electron main/preload/built bundle, verifies sandbox globals, stubs the native
  folder dialog, runs the real spawned fake backend, approves a write that
  creates `dirai-demo.txt`, sends a follow-up chat turn, and checks the launch
  token never appears in the DOM.

## Intentionally not done yet

- FE5 packaging (bundled Python backend executable, signed installers,
  auto-update) and CI wiring for the Electron smoke test.
- Dedicated visual repository-map and symbol-outline UI; the backend includes
  project context, and tool summaries appear in the transcript, but the repo map
  is not yet rendered as its own panel.
- Rich standalone tool-output viewer, conversation history persistence, and
  multi-session/tab management.
- Frontend unit tests beyond Playwright, and visual snapshot baselines
  (cross-OS font rasterization differs; review screenshots manually).
- Live external provider validation through the desktop app; it requires API
  keys and is intentionally out of scope for the fake-LLM path.

## Layout

```
electron/
  main.cjs         BrowserWindow, CSP, backend spawn/token lifecycle, IPC guards
  preload.cjs      contextBridge API exposed as window.dirAi
src/
  main.tsx         React entry + bundled Fontsource imports
  App.tsx          session state, protocol events, transcript, approvals, retry
  components/      Sidebar, Transcript, Composer, ApprovalPanel,
                   WelcomeStage, BootSequence, AmbientField, BrandMark, Icons
  lib/
    backendClient.ts   protocol v1 WebSocket client + safe error mapping
    sessionOptions.ts  policy labels/options and suggested prompts
    theme.ts           light/dark theme persistence
  types.ts         shared UI/bridge types
  styles.css       light/dark theme tokens, glass surfaces, layout, motion
tests/
  helpers.ts       per-test fake backend + injected bridge fixture
  app.spec.ts      Playwright browser e2e coverage
tests-electron/
  electron.spec.ts real Electron smoke test
playwright.config.ts          browser preview server on 127.0.0.1:4317 + Chromium
playwright.electron.config.ts Electron smoke config
```
