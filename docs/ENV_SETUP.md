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
2. Node.js 20 LTS or newer with npm (developed with Node 22 and npm 10).
3. The FE0 shell runs before the backend WebSocket server exists. Install and
   start it from `frontend/`:

   ```powershell
   cd frontend
   npm install
   npm run dev      # Vite on 127.0.0.1:5173 + Electron window
   npm run build    # typecheck + production bundle
   npm run start    # load the built frontend in Electron
   ```

   `npm run dev` uses a local demo adapter; no backend or provider key is
   needed. See `frontend/README.md` for the current scope.
4. Python is needed only for the FE5 packaging checkpoint; the backend ships as
   a bundled executable.
5. The Electron app will connect to `ws://127.0.0.1:<port>`; the backend binds
   only to loopback and requires a per-launch auth token.
6. Verify line endings: `.gitattributes` enforces LF for source files.

## Fake backend

Every regression run uses scripted conversations. The server accepts
`--fake-llm` and never touches a provider or the network in that mode.
