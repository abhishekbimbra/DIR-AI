# Plan changes

Every deviation from the development plans is recorded here with a reason.

## CP0

- **Pins live in `pyproject.toml`, pytest config in `pytest.ini`.**
  The plan names `pyproject.toml` for pins and `pytest.ini` for pytest options;
  tool configuration (ruff, mypy) is kept in `pyproject.toml` to avoid a second
  config file.
- **`scripts/gate.py n` tags only with `--tag`.**
  The plan says the gate script tags. Requiring an explicit flag avoids tagging
  a dirty or partially reviewed tree by accident.
- **`langchain-classic` is pinned during the transition.**
  The legacy ReAct CLI imports it. It is removed when CP6 replaces the loop.
- **The literal `dir_ai/{ui,controller,agent,middleware,tools}` directory was
  deleted.** It was empty and untracked.

## CP1

- **Windows drive and UNC paths are rejected on every platform.**
  The plan asks for Windows path tests skipped off Windows. Rejecting them
  everywhere is stricter and keeps a Linux checkout from ever treating
  `C:\...` or `\\server\...` as a relative filename.
- **Paths over 4096 characters or with a component over 255 bytes are
  rejected up front.** This turns a later `OSError` into a clear sandbox error
  and avoids leaking platform-specific failure details.

## CP3

- **The synchronous LangChain tool registry stays as a transitional adapter,
  but every call now routes through `ToolExecutor`.** The CP6 loop calls the
  executor directly; CP6 removes `get_tools()` from the agent path entirely.
- **`ApprovalKind` includes `read` in addition to write/edit/command.** The
  policy needs a kind to prompt for under `ask-all`; reads are free under
  `auto-read` and `read-only`.
- **CLI deny-with-note syntax is `n: reason`.** This keeps the interactive
  prompt single-line while still carrying feedback to the agent.

## CP5

- **A `fake` provider is a first-class provider.** It is included in `PROVIDERS`
  and `DEFAULT_MODELS`, needs no API key, and `--fake-llm` selects it. It uses
  the same LangChain tool-calling surface as real providers, so the whole
  backend and the WebSocket server can run offline with deterministic output.
- **Retries live in `ProviderClient`, not the provider SDKs.** Each constructor
  gets `max_retries=0`; retryable failures (timeouts, rate limits, connection
  loss) are classified and retried before the first streamed chunk with
  exponential backoff. A failure after output has started is raised, not
  retried, so partial text is never duplicated.
- **Provider error text is redacted of configured API keys** before it reaches
  events, logs, or the UI.

## CP6

- **The agent is a native async tool-calling loop over `ProviderClient`, not
  LangChain's ReAct executor.** `dir_ai/agent/loop.py` streams assistant
  messages, accumulates tool calls (including malformed ones, reported as
  invalid-argument tool results with matching `ToolMessage`s), executes every
  real call through `ToolExecutor.call`, and emits typed protocol events.
  `EventApprovalHandler` wraps any approval handler so `approval.request` and
  `approval.resolved` are always emitted around the decision.
- **Tool schemas live in `dir_ai/tools/schemas.py`, independent of LangChain
  tool objects.** Names match `ToolExecutor` methods exactly, so a model tool
  call maps directly to `executor.call(name, **args)` and the agent package
  never imports raw tool modules.
- **`langchain-classic` and `dir_ai/middleware/` were removed.**
  `middleware/callbacks.py` only served the legacy ReAct runner;
  `middleware/approval.py` was an unused placeholder superseded by
  `dir_ai.approval` and `ToolExecutor`. The synchronous `build_tools()`
  registry remains as a legacy CLI adapter until CP7 wires `run_command`.
- **A turn ends with `status: denied` only when the last tool result was a
  denial and the model produced no final text.** If the model acknowledges
  the denial in text, the turn is `completed`; status always reflects the
  user-visible outcome rather than guessing intent.

## CP7

- **`run_command` now runs processes by default, without a shell.**
  `dir_ai/tools/command.py` executes argv through
  `asyncio.create_subprocess_exec` with stdin closed, a working directory
  resolved inside the sandbox, UTF-8 output decoded with replacement, and
  bounded capture (`MAX_COMMAND_OUTPUT_CHARS = 20_000`, with `truncated` set
  whenever bytes or final formatted text are dropped). `ToolExecutor` still
  accepts an injected `command_runner` for tests or alternate hosts.
- **`ErrorCode.TIMEOUT` was added.** A timeout kills the process tree (process
  group on POSIX, `taskkill /F /T` on Windows, falling back to `Process.kill`)
  and returns `ok=False, error_code=timeout` with partial output. A nonzero
  exit returns `command_failed`; a missing executable returns `not_found`;
  permission and other launch errors return `command_failed`; malformed argv,
  timeouts, and output caps return `invalid_argument` before any approval
  prompt. Generated schemas in `docs/schema/` were regenerated for the new
  enum value.
- **The legacy tool registry now includes `run_command_tool`.** The
  conformance tests check all seven `TOOL_KINDS` in the registry, and the
  earlier "command runner is not configured" failure path is replaced by a
  default-runner execution test.

## CP8

- **Project context is built per loop and appended to the system prompt.**
  `dir_ai/context.py` reads a fixed list of root rule files (`AGENTS.md`,
  `CLAUDE.md`, `.cursorrules`, `.windsurfrules`,
  `.github/copilot-instructions.md`) and a bounded repository map; both are
  read only through `SandboxPolicy`. `build_agent_loop` includes the context by
  default and remains overridable with an explicit `system_prompt` or
  `include_project_context=False`.
- **The repository map walks with `SandboxPolicy.iter_dir` instead of
  `walk`.** It prunes denied, gitignored, symlinked, and generated/VCS/cache
  directories (`node_modules`, `.venv`, `__pycache__`, etc.) before descending,
  so a large workspace is never enumerated in full. Output is deterministic:
  root files first, then subdirectories, each sorted by name.
- **Symbol outlines are lightweight regex scanners, not an index.** Only
  top-level Python, JavaScript/TypeScript, Go, and Rust declarations are
  listed, with per-file file-size, symbol-count, file-count, and character
  caps. Rule content is capped per file and in total and marked truncated.
  Non-rule files are never read for content. The generated prompt states that
  repository context cannot override sandbox, approval, or security rules.

## CP9

- **The loopback WebSocket server lives in `dir_ai/server/`.** `DirAiServer`
  binds `127.0.0.1` only (port `0` picks a free port) and serves one
  independent session per connection. Clients resolve it from
  `server.url` / printed `[DIR-AI] Listening on ws://127.0.0.1:<port>`.
  `dir-ai-server` (`python -m dir_ai.server`) accepts `--fake-llm`,
  `--provider`, `--model`, and `--port`, and reads the per-launch token from
  `DIRAI_AUTH_TOKEN`. A missing or blank token is refused with exit code 2
  before any socket is opened.
- **Handshake errors are explicit and never echo input.** Malformed JSON,
  non-object frames, bad UTF-8, unknown first frames, invalid
  `session.start` fields, and unsupported protocol versions send `error` and
  close `4400`; a missing/wrong token closes `4401` after the auth check, so
  protocol details are not leaked to unauthenticated clients. A silent client
  is closed with `4408` after 10 seconds. `session.start` workspaces are
  resolved and opened through `SandboxPolicy`; missing paths and files return
  `invalid_workspace` with close `4400`. A second `session.start` on a live
  connection returns `already_started` without closing.
- **Each session gets its own sandbox, approval handler, executor, provider
  client, and `AgentLoop`.** The system prompt combines `SYSTEM_PROMPT` with
  `build_project_context(sandbox)`, so rules and the repo map are per
  workspace. The provider client is created per `session.start`, allowing
  `--fake-llm`/scripted fake factories in tests and keeping real provider keys
  server-side. Approval requests flow through `RemoteApprovalHandler`
  (default 60 s timeout denies) wrapped by `EventApprovalHandler`; decisions
  for unknown, duplicate, or expired requests are ignored.
- **One turn per connection at a time.** Turns run as background tasks while
  the receive loop keeps processing `approval.decision`, `policy.set`, and
  `session.start`; a second `chat.send` while a turn is active returns
  `error(busy)` with the rejected `turn_id` and does not disturb the active
  turn. `policy.set` replaces the executor's `ApprovalPolicy` immediately and
  emits `policy.changed` even mid-turn. Unexpected loop failures emit a fixed
  `internal_error` message plus `turn.done(status="error")`, never exception
  details.
- **Outbound frames stay bounded.** Assistant deltas longer than 8 000
  characters are split into multiple `assistant.delta` events sharing the
  same `message_id`; error messages over 4 000 characters are clipped with
  ` [truncated]`. WebSocket send failures mark the session closed so a
  disconnected client is not retried, and disconnect cancels the active turn
  task. Binary frames are accepted when they decode as UTF-8 JSON objects.
- **Tests opt in to loopback sockets.** `tests/unit/test_server.py` and
  `tests/unit/test_server_cli.py` use `pytest.mark.enable_socket`; all other
  tests keep the `--disable-socket` default. CLI tests cover missing tokens,
  configuration errors, `--fake-llm` without provider keys, startup errors,
  and cancellation cleanup.

## Cross-cutting

- **Backend tests run on Windows as well as Linux.** Test fixtures write LF
  explicitly (`newline="\n"`) so diffs, snapshots, and approval labels are
  byte-identical on every platform; production code still preserves CRLF as
  required. On Windows, `tests/conftest.py` installs a loopback
  `socket.socketpair` shim because asyncio's Proactor event loop needs a
  socketpair and `pytest-socket` blocks AF_INET sockets. The guarded
  `socket.socket` stays in place, so tests still cannot reach external
  networks. Symlink-only sandbox tests skip when the OS refuses symlink
  creation (Windows without Developer Mode); drive-letter, UNC, and rooted
  paths are rejected on every platform.
- **FE0 frontend shell started before `cp9-done`.** The user asked to begin the
  Electron frontend now. `frontend/` contains the FE0 desktop shell with a
  local demo adapter (`src/lib/demoBackend.ts`) because `docs/PROTOCOL.md` and
  `docs/schema/` only appear with CP4/CP9. The adapter fabricates UI-shaped
  demo replies and approval requests; it never touches files or the network and
  will be replaced by the authenticated WebSocket client at CP9. Backend
  checkpoint status is unchanged (CP4 remains next).

## Frontend integration (FE0 → FE1)

- **The demo adapter was replaced once CP9 delivered the protocol.** After
  `cp9-done`, `frontend/src/lib/demoBackend.ts` was deleted and
  `frontend/src/lib/backendClient.ts` now speaks the real `docs/PROTOCOL.md`
  v1 WebSocket protocol (`session.start`, `chat.send`, `approval.decision`,
  `policy.set`). This supersedes the temporary FE0 demo-adapter arrangement
  above; the historical note is kept for context.
- **Electron main spawns and owns the local backend.** It generates a fresh
  24-byte hex launch token per spawn, starts `<python> -m dir_ai.server
  --port 0 --fake-llm`, passes the token only via the child's
  `DIRAI_AUTH_TOKEN` environment, parses the printed loopback URL, and stops
  the process tree on `before-quit` (Windows uses `taskkill /T /F`). Python is
  resolved from `DIRAI_PYTHON`, then the repository `.venv`, then `PATH`.
  `--fake-llm` is the default so the desktop app and all frontend tests need no
  provider keys; `DIRAI_BACKEND_REAL=1` opts into configured real providers.
- **The token reaches the renderer only through the guarded preload bridge.**
  `window.dirAi.getBackendConnection()` returns `{ url, token }` to the trusted
  frame; `BackendClient` sends it once in `session.start` and never logs or
  renders it. Backend stderr kept for startup diagnostics is redacted of the
  token. Renderer IPC handlers reject frames outside the dev server URL or the
  exact built `dist/index.html` file URL.
- **Browser e2e tests run against real fake-LLM backends.** Each Playwright
  test starts its own `python -m dir_ai.server --fake-llm --port 0` with a fresh
  token and temp workspace, and injects a same-shape `window.dirAi` bridge via
  `addInitScript` because browser preview has no Electron preload. No
  test-only code path exists in the app. The separate Electron smoke test
  (`npm run test:electron`, `tests-electron/electron.spec.ts`) launches the real
  main/preload/built bundle and verifies spawn, sandboxing, approval-gated file
  writes, streaming chat, and token absence from the DOM.
- **Playwright browser preview moved to port 4317 with no server reuse.** Port
  4173 was occupied by an unrelated local server, causing tests to hit the
  wrong app. The config now uses `127.0.0.1:4317`, `--strictPort`, and
  `reuseExistingServer: false`.
- **Local `error(busy)` recovers the UI gate.** The server rejects a second
  turn while one is active without sending `turn.done`; the client treats a
  `busy` or `invalid_turn` error for the active turn as terminal so the
  composer does not remain locked.
