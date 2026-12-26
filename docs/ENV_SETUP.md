# Environment setup

## WSL / Linux (backend)

1. Python 3.11+ (this repo uses 3.13) and `uv`.
2. Keep the repo on the Linux filesystem, e.g. `~/projects/DIR-AI`, not `/mnt/c`.
3. Install:

   ```bash
   uv sync --all-groups
   cp .env.example .env
   ```

4. Provider keys (`GOOGLE_API_KEY`, `GROQ_API_KEY`, `MISTRAL_API_KEY`) are only
   needed for live runs. Ollama and LM Studio need no key.
5. Run the gate:

   ```bash
   python scripts/gate.py 0
   ```

### Local model servers from WSL

- Ollama: `OLLAMA_BASE_URL=http://127.0.0.1:11434`
- LM Studio: start the local server, then
  `LMSTUDIO_BASE_URL=http://127.0.0.1:1234/v1`
- If LM Studio runs on Windows and the backend in WSL, add to
  `%UserProfile%\.wslconfig`:

  ```ini
  [wsl2]
  networkingMode=mirrored
  ```

  then run `wsl --shutdown` and restart.

## Windows (backend)

1. Install Python 3.13 and `uv` (or let `uv` fetch Python 3.13).
2. From PowerShell in the repository root:

   ```powershell
   uv sync --all-groups --python 3.13
   Copy-Item .env.example .env
   .venv\Scripts\python.exe scripts\gate.py 3
   ```

3. `.venv\Scripts\python.exe` is preferred over `uv run` so the interpreter
   stays pinned to the 3.13 environment created above.
4. Some sandbox tests create symlinks. On Windows without Developer Mode or
   elevated privileges those tests skip automatically; enable Developer Mode
   to run them, while the rest of the sandbox coverage still enforces the
   policy. The test harness allows only asyncio's loopback socketpair shim;
   external network access remains blocked by `pytest-socket`.
5. Ollama and LM Studio run natively on `127.0.0.1` using the URLs in
   `.env.example`.

## Windows (Electron frontend)

1. Clone the repository with Git (do not copy folders).
2. Install Python 3.13 and the backend environment from the repository root
   (`uv sync --all-groups --python 3.13`); Electron main spawns
   `.venv\Scripts\python.exe -m dir_ai.server` at runtime.
3. Install Node.js 20 LTS or newer with npm (developed with Node 22 and npm 10).
4. Install and start the desktop app from `frontend/`:

   ```powershell
   cd frontend
   npm install
   npm run dev      # Vite on 127.0.0.1:5173 + Electron window
   npm run build    # typecheck + production bundle
   npm run start    # load the built frontend in Electron
   ```

   By default Electron main spawns the local backend with `--fake-llm`; no
   provider key or external network access is needed. The launch token is
   generated in main, passed only in `DIRAI_AUTH_TOKEN`, and never rendered.
   Override the interpreter with `DIRAI_PYTHON`; set `DIRAI_BACKEND_REAL=1` to
   omit `--fake-llm` and use the provider configuration from the repository
   environment. See `frontend/README.md` for details.
5. Frontend tests (from `frontend/`): run `npm run test:e2e` for the browser
   suite and `npm run test:electron` for the real Electron smoke test. Both
   spawn their own `--fake-llm` server and need the repository `.venv`; the
   browser suite also needs `npx playwright install chromium` once.
6. FE5 packaging (bundling the Python backend as an executable, signed
   installers, auto-update) is still pending; for now the desktop app uses the
   repository `.venv` at runtime.
7. Verify line endings: `.gitattributes` enforces LF for source files.

## Fake backend

Every regression run uses scripted conversations. The server accepts
`--fake-llm` and never touches a provider or the network in that mode.
