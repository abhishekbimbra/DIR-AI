# Execution progress

Updated at every checkpoint gate. Tests are cumulative.

| Checkpoint | Status | Gate result |
| --- | --- | --- |
| CP0 | done | 23 tests, 26% cov, ruff/mypy clean, fresh-venv install verified |
| CP1 | done | 71 tests, sandbox 100% branch, 3k-case fuzz |
| CP2 | done | 109 tests, sandbox 100% branch, raw-I/O static check |
| CP3 | done | 171 tests, approval/policy/diff/sandbox 100% |
| CP4 | done | 201 tests, events 100% branch, PROTOCOL.md + 12 schemas |
| CP5 | done | 231 tests, events/providers 100% branch, fake provider + --fake-llm |
| CP6 | done | 253 tests, 88% cov; native tool-calling loop + schema tool defs; agent/schemas 100% branch |
| CP7 | done | 310 tests, 89% cov; async no-shell command runner, timeout kill, UTF-8 bounded output, `ErrorCode.TIMEOUT`; command 100% branch |
| CP8 | done | 330 tests; bounded project rules + repo map + symbol outlines; context 100% branch |
| CP9 | done | 386 tests; loopback WS server, handshake/auth/close codes, per-session loop + approvals + policy; server 100% branch |
| Live | not started | — |

Frontend note: the Electron shell (`frontend/`) was started early as FE0 and
now connects to the real CP9 loopback WebSocket server through the FE1
integration (`BackendClient`, main-process backend spawn/token lifecycle,
approval/policy/tool streaming UI). Browser Playwright e2e and the real Electron
smoke test run against local `--fake-llm` backends; no provider keys are
required. Frontend packaging (FE5) and live provider validation remain open.
Recorded in `docs/PLAN_CHANGES.md`.
