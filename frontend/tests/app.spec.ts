import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

/**
 * Skip the intro for tests that are not about it. The boot overlay plays once
 * per session; marking the session as booted matches an ordinary second launch.
 */
async function openApp(page: Page) {
  await page.addInitScript(() => {
    window.sessionStorage.setItem("dir-ai:booted", "1");
  });
  await page.goto("/");
  await expect(page.locator(".app-shell")).toHaveClass(/is-ready/);
}

test.describe("boot sequence", () => {
  test("shows the editorial intro and can be skipped", async ({ page }) => {
    await page.goto("/");
    const boot = page.locator(".boot");
    await expect(boot).toBeVisible();
    await expect(boot.getByRole("heading", { name: "DIR—AI" })).toBeVisible();
    await expect(boot.getByText("Preparing your workspace")).toBeVisible();

    await page.getByRole("button", { name: /Skip intro/ }).click();
    await expect(boot).toBeHidden();
    await expect(page.locator(".app-shell")).toHaveClass(/is-ready/);
    // The intro is not replayed after it has finished once.
    await page.reload();
    await expect(page.getByRole("heading", { name: "Read the room." })).toBeVisible();
  });

  test("is skipped under prefers-reduced-motion", async ({ browser }) => {
    const context = await browser.newContext({ reducedMotion: "reduce" });
    const page = await context.newPage();
    await page.goto("/");
    await expect(page.locator(".boot")).toHaveCount(0);
    await expect(page.locator(".app-shell")).toHaveClass(/is-ready/);
    await context.close();
  });
});

test.describe("workspace shell", () => {
  test.beforeEach(async ({ page }) => {
    await openApp(page);
  });

  test("renders the welcome stage and default policy", async ({ page }) => {
    await expect(page).toHaveTitle("DIR-AI");
    await expect(page.getByRole("heading", { name: "DIR-AI" })).toBeVisible();
    await expect(
      page.getByRole("heading", { name: /Read the room\./ }),
    ).toBeVisible();
    await expect(page.getByText("Unbound workspace")).toBeVisible();
    await expect(page.getByRole("radio", { name: "Auto-read" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    await expect(page.locator(".composer textarea")).toBeEnabled();
    await expect(page.getByRole("button", { name: "Send message" })).toBeDisabled();
  });

  test("selects the browser preview folder when no bridge is present", async ({ page }) => {
    await page.getByRole("button", { name: /Choose a folder/ }).click();
    await expect(page.getByRole("heading", { name: "browser-preview" })).toBeVisible();
    await expect(page.getByRole("button", { name: /browser-preview/ })).toBeVisible();
    await expect(page.locator(".sidebar-footer")).toContainText("browser preview");
  });

  test("supports arrow-key navigation across policy radios", async ({ page }) => {
    const autoRead = page.getByRole("radio", { name: "Auto-read" });
    const readOnly = page.getByRole("radio", { name: "Read-only" });
    const askAll = page.getByRole("radio", { name: "Ask all" });

    await autoRead.focus();
    await page.keyboard.press("ArrowDown");
    await expect(readOnly).toBeFocused();
    await expect(readOnly).toHaveAttribute("aria-checked", "true");
    await expect(page.locator(".policy-description")).toContainText(
      "Inspection only",
    );
    await expect(page.locator(".panel-heading")).toContainText("Read-only");
    await expect(page.locator(".gate-list")).toContainText("denied");

    await page.keyboard.press("ArrowRight");
    await expect(askAll).toBeFocused();
    await expect(askAll).toHaveAttribute("aria-checked", "true");
    await expect(page.locator(".policy-description")).toContainText(
      "Every read, write, edit, and command",
    );

    await page.keyboard.press("ArrowUp");
    await expect(readOnly).toBeFocused();
  });

  test("switches between light and dark themes, persists the choice, and keeps glass blur", async ({
    page,
  }) => {
    const toggle = page.getByRole("switch", { name: "Dark mode" });
    await expect(toggle).toHaveAttribute("aria-checked", "false");
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");

    const filters = await page.evaluate(() =>
      [".sidebar", ".topbar", ".prompt-deck", ".composer", ".approval-panel"].map(
        (selector) => getComputedStyle(document.querySelector(selector)!).backdropFilter,
      ),
    );
    for (const filter of filters) {
      expect(filter).toContain("blur");
    }

    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-checked", "true");
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

    const paper = await page.evaluate(
      () => getComputedStyle(document.body).backgroundColor,
    );
    expect(paper).toBe("rgb(16, 18, 15)");

    await page.reload();
    await expect(page.locator(".app-shell")).toHaveClass(/is-ready/);
    const persisted = page.getByRole("switch", { name: "Dark mode" });
    await expect(persisted).toHaveAttribute("aria-checked", "true");
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

    await page.setViewportSize({ width: 966, height: 603 });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
    await expect(persisted).toBeVisible();

    await persisted.click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  });

  test("follows the OS dark preference on a first visit", async ({ browser }) => {
    const context = await browser.newContext({ colorScheme: "dark" });
    const page = await context.newPage();
    await page.addInitScript(() => {
      window.sessionStorage.setItem("dir-ai:booted", "1");
    });
    await page.goto("/");
    await expect(page.locator(".app-shell")).toHaveClass(/is-ready/);
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await expect(page.getByRole("switch", { name: "Dark mode" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    await context.close();
  });

  test("focuses the composer with Ctrl+K and sends with Enter", async ({ page }) => {
    const input = page.getByRole("textbox", { name: "Message DIR-AI" });
    await page.keyboard.press("Control+K");
    await expect(input).toBeFocused();

    await input.fill("Hello there");
    await expect(page.getByRole("button", { name: "Send message" })).toBeEnabled();
    await page.keyboard.press("Enter");

    await expect(page.locator(".message-user")).toContainText("Hello there");
    await expect(page.locator(".message-assistant")).toContainText("Local demo turn", {
      timeout: 5_000,
    });
    await expect(input).toHaveValue("");
    await expect(input).toBeFocused();
  });
});

test.describe("approval gate", () => {
  test.beforeEach(async ({ page }) => {
    await openApp(page);
  });

  test("holds a write diff until approved, then records the decision", async ({ page }) => {
    await page.getByRole("button", { name: /Draft a precise edit/ }).click();

    await expect(page.locator(".message-user")).toContainText(
      "Add a helper to src/greeter.py",
    );
    await expect(page.locator(".approval-active")).toBeVisible({ timeout: 5_000 });
    await expect(page.locator(".panel-status-held")).toHaveText("Held");
    await expect(page.locator(".approval-target")).toHaveText("src/greeter.py");
    await expect(page.locator(".diff-shell")).toBeVisible();
    await expect(page.locator(".diff-stat-add")).toHaveText("+4");
    await expect(page.locator(".diff-stat-remove")).toHaveText("−1");

    const input = page.locator(".composer textarea");
    await expect(input).toBeDisabled();
    await expect(input).toHaveAttribute("placeholder", /Resolve the pending request/);

    await page.getByRole("button", { name: "Approve change" }).click();
    await expect(page.locator(".approval-active")).toHaveCount(0);
    await expect(page.locator(".empty-approval")).toContainText("Gate is clear");
    await expect(page.locator(".message-system").last()).toContainText(
      "Approval recorded · write · src/greeter.py",
    );
    await expect(input).toBeEnabled();
  });

  test("denies a command request and leaves the workspace untouched", async ({ page }) => {
    await page.getByRole("button", { name: /Run a guarded check/ }).click();
    await expect(page.locator(".approval-active")).toBeVisible({ timeout: 5_000 });
    await expect(page.locator(".kind-chip")).toHaveText("Command");
    await expect(page.locator(".command-view pre")).toContainText("npm test");

    await page.getByRole("button", { name: "Deny" }).click();
    await expect(page.locator(".approval-active")).toHaveCount(0);
    await expect(page.locator(".message-system").last()).toContainText(
      "Request denied · command · npm",
    );
  });

  test("read-only policy refuses mutations without opening the gate", async ({ page }) => {
    await page.getByRole("radio", { name: "Read-only" }).click();
    await page.getByRole("button", { name: /Draft a precise edit/ }).click();

    await expect(page.locator(".message-assistant")).toContainText(
      "Read-only policy is active",
      { timeout: 5_000 },
    );
    await expect(page.locator(".approval-active")).toHaveCount(0);
    await expect(page.locator(".empty-approval")).toBeVisible();
  });
});

test.describe("responsive layout", () => {
  // 966x603 approximates the content area at Electron's 980x640 minimum
  // window size; 1000x650 is the narrowest two-column layout above the
  // single-column breakpoint.
  for (const viewport of [
    { width: 1440, height: 900 },
    { width: 1280, height: 800 },
    { width: 1024, height: 720 },
    { width: 1000, height: 650 },
    { width: 966, height: 603 },
  ]) {
    test(`fits ${viewport.width}x${viewport.height} without horizontal overflow`, async ({
      page,
    }) => {
      await page.setViewportSize(viewport);
      await openApp(page);

      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth,
      );
      expect(overflow).toBeLessThanOrEqual(0);

      await expect(page.getByRole("heading", { name: /Read the room\./ })).toBeVisible();
      await expect(page.locator(".composer textarea")).toBeVisible();

      if (viewport.height <= 640) {
        // At the minimum window size the welcome stage scrolls inside the
        // chat panel rather than pushing the composer off-screen.
        const composerBox = await page.locator(".composer-wrap").boundingBox();
        expect(composerBox).not.toBeNull();
        expect(composerBox!.y + composerBox!.height).toBeLessThanOrEqual(viewport.height);
      }
    });
  }
});
