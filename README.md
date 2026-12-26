# DIR-AI

A local, sandboxed directory-intelligence coding agent. Python backend first,
Electron desktop frontend second.

The backend is developed against two checkpoint plans:

- Backend plan: CP0 → CP9, then live validation.
- Electron plan: FE0 → FE5. The FE0 shell and its FE1 local-backend
  integration are in place against the real CP9 WebSocket protocol (see
  `docs/PLAN_CHANGES.md`).

Both plans live in `plans/` on the development machine (ignored by git). The
committed source of truth for the protocol is `docs/PROTOCOL.md` plus
`docs/schema/` (published with CP4/CP9).

## Quick start (WSL/Linux)

```bash
uv sync --all-groups
cp .env.example .env          # add a provider key, or use a local provider
uv run dir-ai --help
uv run dir-ai                 # interactive CLI
```

## Quick start (Windows PowerShell)

```powershell
uv sync --all-groups --python 3.13
Copy-Item .env.example .env   # add a provider key, or use a local provider
.venv\Scripts\python.exe -m dir_ai --help
.venv\Scripts\python.exe -m dir_ai             # interactive CLI
```

## Desktop frontend (Electron)

Set up the Python environment above first, then install Node 20+ dependencies:

```powershell
cd frontend
npm install
npm run dev      # Vite dev server + Electron window; spawns the local fake-LLM backend
npm run build    # typecheck + production bundle
npm run start    # launch Electron against the built bundle
npm run test:e2e       # browser Playwright suite against real --fake-llm backends
npm run test:electron  # real Electron main/preload smoke test
```

No provider keys are needed: Electron main automatically spawns
`.venv` Python with `python -m dir_ai.server --fake-llm --port 0` and passes a
per-launch auth token only in the child environment. Set `DIRAI_PYTHON` to
override the interpreter or `DIRAI_BACKEND_REAL=1` to skip `--fake-llm` for a
configured real provider. See `frontend/README.md` and `docs/ENV_SETUP.md`.

Local providers need no key:

```bash
DIRAI_PROVIDER=ollama uv run dir-ai
DIRAI_PROVIDER=lmstudio uv run dir-ai
```

## Development

```bash
uv run pytest                 # unit + integration + contract (network blocked)
uv run ruff check .
uv run ruff format --check .
uv run mypy dir_ai
python scripts/gate.py 0      # checkpoint gate (add --tag to tag the gate)
```

Live provider tests are excluded by default and marked `live`:

```bash
uv run pytest -m live
```

On Windows use `.venv\Scripts\python.exe` in place of `uv run`:

```powershell
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe scripts\gate.py 3
```

## Layout

```
dir_ai/
  config.py        validated settings, env loading
  main.py          CLI entry point
  sandbox.py       path/secret policy (CP1)
  tools/           typed tools behind the sandbox (CP2)
  approval.py      approval protocol and handlers (CP3)
  policy.py        ask-all / auto-read / read-only (CP3)
  events.py        typed, versioned event stream (CP4)
  providers.py     provider factory, errors, retries (CP5)
  agent/           native tool-calling loop (CP6)
  context.py       repo map and project rules (CP8)
  server/          localhost WebSocket protocol (CP9)
frontend/          Electron + React + TypeScript desktop app (FE0/FE1)
  electron/        main process, backend lifecycle, preload bridge
  src/             UI, protocol v1 WebSocket client, session state
  tests/           Playwright browser e2e against real fake-LLM backends
  tests-electron/  real Electron main/preload smoke test
tests/
  unit/ integration/ contract/ e2e_fake/ live/ fixtures/
```

## Security invariants

- All file access goes through `dir_ai/sandbox.py`.
- Writes and commands require approval according to the active policy.
- Secrets are never logged, never emitted in events, and never returned to a UI.
- The server binds to `127.0.0.1` and requires a per-launch auth token.

## Status

See `docs/EXECUTION_PROGRESS.md` for the current checkpoint and gate results.
