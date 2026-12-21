# DIR-AI desktop frontend

Electron + React + TypeScript shell for the DIR-AI desktop app.

This is the **FE0** scaffold, started early while backend CP4 is still next.
The backend WebSocket protocol (`docs/PROTOCOL.md`, `docs/schema/`) does not
exist until CP9, so this shell currently runs against a local demo adapter and
never touches files or the network.

## Scripts

Run from `frontend/`:

| Command | Purpose |
| --- | --- |
| `npm install` | Install dependencies (Node 20+; lockfile committed) |
| `npm run dev` | Vite dev server on `127.0.0.1:5173` + Electron window |
| `npm run build` | TypeScript typecheck + Vite production bundle in `dist/` |
| `npm run start` | Launch Electron against the built `dist/` bundle |
| `npm run typecheck` | TypeScript check only |
| `npm run preview` | Browser-only Vite preview (no `window.dirAi` bridge) |

## What works now

- Secure Electron shell: `contextIsolation: true`, `nodeIntegration: false`,
  `sandbox: true`, navigation and popup windows denied, strict production CSP
  (`script-src 'self'`; dev-only relaxation for the React refresh preamble).
- Native folder picker via the preload bridge (`window.dirAi.selectWorkspace`).
- Three approval policy modes mapped to the backend semantics:
  `ask-all`, `auto-read`, `read-only`.
- Transcript, composer, suggested prompts, and an approval queue panel with
  kind chips (`read` / `write` / `edit` / `command`), diff highlighting, and
  approve/deny actions.
- Demo adapter (`src/lib/demoBackend.ts`) that fabricates replies and approval
  payloads for prompts containing read/write/run intents.
- Animated "signal room" UI: a skippable boot sequence, pointer-reactive
  canvas constellation, orbiting core, staggered reveal motion, and an
  approval-gate alert card. Animations use transform/opacity, pause when the
  window is hidden, and are disabled under `prefers-reduced-motion`.
- Keyboard polish: `Ctrl/Cmd+K` focuses the composer; policy radios support
  arrow-key navigation; the transcript is a polite log region.

## Intentionally not done yet

- Real WebSocket transport, auth token handshake, and typed event stream
  (waiting on CP9).
- Repo map, streaming responses, tool output rendering, retries, local
  provider setup, and FE5 packaging.
- Frontend unit/e2e test harness (will be added with the protocol client).

## Integration contract assumptions (to verify at CP9)

- Server binds to `ws://127.0.0.1:<port>` only and requires a per-launch token
  supplied by the Electron main process, not rendered in the UI.
- Secrets never appear in events or the DOM.
- Approval requests carry kind, target, summary, optional diff/command/cwd, and
  are resolved by approval/deny decisions that match `dir_ai/approval.py`.
- Policy names mirror `dir_ai/policy.py` (`ask-all`, `auto-read`, `read-only`).

## Layout

```
electron/
  main.cjs         BrowserWindow, CSP, IPC handlers, navigation guards
  preload.cjs      contextBridge API exposed as window.dirAi
src/
  App.tsx          session state, transcript, approval flow
  components/      Sidebar, Transcript, Composer, ApprovalPanel,
                   WelcomeStage, BootSequence, AmbientField, Icons
  lib/             demoBackend.ts (FE0 temporary adapter)
  types.ts         shared UI/protocol placeholder types
  styles.css       dark desktop layout, motion system, reduced-motion rules
```
