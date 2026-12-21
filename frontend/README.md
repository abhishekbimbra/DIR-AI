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
| `npm run test:e2e` | Playwright suite against a production preview build |

The Playwright suite needs a browser binary once per machine:
`npx playwright install chromium` (run from `frontend/`).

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
- Playwright coverage (`tests/app.spec.ts`) for the boot sequence and
  reduced-motion skip, workspace preview, policy keyboard navigation, composer
  shortcuts, the write/command/read-only approval flow, theme switching and
  persistence, backdrop-filter presence, and overflow checks at desktop through
  minimum window sizes.

## Intentionally not done yet

- Real WebSocket transport, auth token handshake, and typed event stream
  (waiting on CP9).
- Repo map, streaming responses, tool output rendering, retries, local
  provider setup, and FE5 packaging.
- Frontend unit tests beyond the Playwright e2e suite, and visual snapshot
  baselines (cross-OS font rasterization differs; review screenshots manually).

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
  main.tsx         React entry + bundled Fontsource imports
  App.tsx          session state, transcript, approval flow
  components/      Sidebar, Transcript, Composer, ApprovalPanel,
                   WelcomeStage, BootSequence, AmbientField, BrandMark, Icons
  lib/             demoBackend.ts (FE0 temporary adapter), theme.ts
  types.ts         shared UI/protocol placeholder types
  styles.css       light/dark theme tokens, glass surfaces, layout, motion
tests/
  app.spec.ts      Playwright e2e coverage for shell, gate, and responsive layout
playwright.config.ts  preview server + Chromium project
```
