import fs from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { _electron as electron, expect, test } from "@playwright/test";

const require = createRequire(import.meta.url);
const electronPath = require("electron") as unknown as string;
const FRONTEND_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("Electron main spawns the fake backend, binds a workspace, and gates a write", async () => {
  const workspace = fs.mkdtempSync(path.join(os.tmpdir(), "dirai-electron-"));
  fs.writeFileSync(path.join(workspace, "README.md"), "# Electron workspace\n", "utf8");
  const app = await electron.launch({
    executablePath: electronPath,
    args: [FRONTEND_ROOT],
    cwd: FRONTEND_ROOT,
    env: {
      ...process.env,
      DIRAI_BACKEND_REAL: "0",
    },
  });

  try {
    const window = await app.firstWindow();
    await window.waitForLoadState("domcontentloaded");
    await expect(window.locator(".app-shell")).toHaveClass(/is-ready/);

    // The renderer is sandboxed: Node globals are absent and the bridge is explicit.
    const globals = await window.evaluate(() => ({
      hasDirAi: typeof window.dirAi?.getBackendConnection === "function",
      hasProcess: typeof (window as unknown as { process?: unknown }).process !== "undefined",
      hasRequire: typeof (window as unknown as { require?: unknown }).require !== "undefined",
    }));
    expect(globals).toEqual({ hasDirAi: true, hasProcess: false, hasRequire: false });

    await app.evaluate(({ dialog }, workspacePath) => {
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [workspacePath] });
    }, workspace);

    await window.getByRole("button", { name: /Choose a folder/ }).click();
    await expect(window.locator(".topbar-heading h2")).toHaveText(path.basename(workspace));
    await expect(window.locator(".badge-status")).toContainText("Session · ready");

    await window.getByRole("button", { name: /Draft a precise edit/ }).click();
    await expect(window.locator(".approval-active")).toBeVisible();
    await expect(window.locator(".approval-target")).toHaveText("dirai-demo.txt");
    await window.getByRole("button", { name: "Approve change" }).click();
    await expect(window.locator(".approval-active")).toHaveCount(0);

    const target = path.join(workspace, "dirai-demo.txt");
    await expect
      .poll(() => (fs.existsSync(target) ? fs.readFileSync(target, "utf8") : ""), {
        timeout: 15_000,
      })
      .toBe("Created by the DIR-AI fake model.\n");
    await expect(window.locator(".message-assistant").last()).toContainText("write_file");
    await expect(window.locator(".message-assistant .streaming-caret")).toHaveCount(0);

    const input = window.getByRole("textbox", { name: "Message DIR-AI" });
    await input.fill("Hello there");
    await input.press("Enter");
    await expect(window.locator(".message-assistant").last()).toContainText(
      "DIR-AI fake model is active.",
    );
    await expect(window.locator(".message-assistant .streaming-caret")).toHaveCount(0);

    const connection = await window.evaluate(() => window.dirAi!.getBackendConnection());
    expect(connection.url).toMatch(/^ws:\/\/127\.0\.0\.1:\d+$/);
    expect(connection.token).toMatch(/^[0-9a-f]{48}$/);
    expect(await window.content()).not.toContain(connection.token);
  } finally {
    await app.close();
    fs.rmSync(workspace, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
  }
});
