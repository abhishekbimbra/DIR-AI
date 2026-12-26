import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { test as base, expect, type Page } from "@playwright/test";

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const LISTENING = /^\[DIR-AI\] Listening on (ws:\/\/127\.0\.0\.1:\d+)$/;

export interface TestBackend {
  url: string;
  token: string;
}

interface BridgeConfig {
  workspace: { path: string; name: string };
  connection: TestBackend;
  failAttempts?: number;
}

function resolvePython(): string {
  if (process.env.DIRAI_PYTHON) {
    return process.env.DIRAI_PYTHON;
  }
  const venv =
    process.platform === "win32"
      ? path.join(REPO_ROOT, ".venv", "Scripts", "python.exe")
      : path.join(REPO_ROOT, ".venv", "bin", "python");
  if (fs.existsSync(venv)) {
    return venv;
  }
  return process.platform === "win32" ? "python" : "python3";
}

function stopChild(child: ChildProcessWithoutNullStreams): Promise<void> {
  if (child.exitCode !== null || child.signalCode !== null) {
    return Promise.resolve();
  }
  return new Promise((resolve) => {
    const timer = setTimeout(() => resolve(), 3_000);
    child.once("exit", () => {
      clearTimeout(timer);
      resolve();
    });
    try {
      child.kill();
    } catch {
      clearTimeout(timer);
      resolve();
    }
  });
}

function startBackend(): Promise<{ backend: TestBackend; stop: () => Promise<void> }> {
  return new Promise((resolve, reject) => {
    const token = crypto.randomBytes(24).toString("hex");
    const child = spawn(
      resolvePython(),
      ["-m", "dir_ai.server", "--fake-llm", "--port", "0"],
      {
        cwd: REPO_ROOT,
        env: {
          ...process.env,
          DIRAI_AUTH_TOKEN: token,
          PYTHONUNBUFFERED: "1",
          PYTHONIOENCODING: "utf-8",
        },
        stdio: ["ignore", "pipe", "pipe"],
        windowsHide: true,
      },
    );
    const stop = () => stopChild(child);
    let settled = false;
    let stdoutBuffer = "";
    let stderrTail = "";

    const fail = (error: Error) => {
      if (settled) {
        return;
      }
      settled = true;
      clearTimeout(timer);
      void stop().finally(() => reject(error));
    };

    const timer = setTimeout(() => {
      fail(new Error(`Local backend did not start in time. ${stderrTail.trim()}`));
    }, 20_000);

    child.stdout.setEncoding("utf8");
    child.stdout.on("data", (chunk: string) => {
      stdoutBuffer += chunk;
      let newline = stdoutBuffer.indexOf("\n");
      while (newline >= 0) {
        const line = stdoutBuffer.slice(0, newline).replace(/\r$/, "").trim();
        stdoutBuffer = stdoutBuffer.slice(newline + 1);
        const match = LISTENING.exec(line);
        if (match && !settled) {
          settled = true;
          clearTimeout(timer);
          resolve({ backend: { url: match[1], token }, stop });
        }
        newline = stdoutBuffer.indexOf("\n");
      }
    });

    child.stderr.setEncoding("utf8");
    child.stderr.on("data", (chunk: string) => {
      stderrTail = (stderrTail + chunk).slice(-2_000);
    });

    child.on("error", (error) => {
      fail(new Error(`Could not launch the local backend: ${error.message}`));
    });
    child.on("exit", (code) => {
      fail(
        new Error(
          `Local backend exited before it was ready (code ${code ?? "null"}). ${stderrTail.trim()}`,
        ),
      );
    });
  });
}

/**
 * The browser preview has no Electron preload, so tests inject a bridge with
 * the same shape as `frontend/electron/preload.cjs`. Production code only
 * reads `window.dirAi`; no test-only path exists in the app.
 */
export async function openApp(page: Page, bridge?: BridgeConfig): Promise<void> {
  await page.addInitScript((config) => {
    window.sessionStorage.setItem("dir-ai:booted", "1");
    if (!config) {
      return;
    }
    let remainingFailures = config.failAttempts ?? 0;
    const dirAi = {
      platform: "win32",
      selectWorkspace: async () => config.workspace,
      getAppInfo: async () => ({
        platform: "win32",
        version: "0.1.0",
        electron: "45.8.2",
        chrome: "140.0.0.0",
        isPackaged: false,
      }),
      getBackendConnection: async () => {
        if (remainingFailures > 0) {
          remainingFailures -= 1;
          throw new Error("simulated backend startup failure");
        }
        return config.connection;
      },
    };
    Object.defineProperty(window, "dirAi", { value: dirAi, configurable: true });
  }, bridge);
  await page.goto("/");
  await expect(page.locator(".app-shell")).toHaveClass(/is-ready/);
}

export async function openBoundApp(
  page: Page,
  backend: TestBackend,
  workspace: string,
  options: { failAttempts?: number; expectReady?: boolean } = {},
): Promise<void> {
  const workspaceName = path.basename(workspace);
  const expectReady = options.expectReady ?? true;
  await openApp(page, {
    workspace: { path: workspace, name: workspaceName },
    connection: backend,
    failAttempts: options.failAttempts,
  });
  await page.getByRole("button", { name: /Choose a folder/ }).click();
  await expect(page.locator(".topbar-heading h2")).toHaveText(workspaceName);
  if (expectReady) {
    await expect(page.locator(".badge-status")).toContainText("Session · ready");
  }
}

export const test = base.extend<{ backend: TestBackend; workspace: string }>({
  backend: async ({}, use) => {
    const running = await startBackend();
    try {
      await use(running.backend);
    } finally {
      await running.stop();
    }
  },
  workspace: async ({}, use) => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "dirai-e2e-"));
    fs.writeFileSync(path.join(dir, "README.md"), "# E2E workspace\n", "utf8");
    try {
      await use(dir);
    } finally {
      fs.rmSync(dir, { recursive: true, force: true, maxRetries: 3, retryDelay: 100 });
    }
  },
});
