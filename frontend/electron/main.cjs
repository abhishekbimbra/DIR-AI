const { app, BrowserWindow, dialog, ipcMain, nativeTheme } = require("electron");
const { spawn } = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

const devServerUrl = process.env.VITE_DEV_SERVER_URL;
const isDev = !app.isPackaged && Boolean(devServerUrl);
const devServerRoot = devServerUrl ? devServerUrl.replace(/\/+$/, "") : "";
const rendererFileUrl = pathToFileURL(path.join(__dirname, "..", "dist", "index.html")).href;

let mainWindow = null;

const backend = {
  child: null,
  connection: null,
  starting: null,
  token: null,
  stderrTail: "",
};

function backendRoot() {
  return app.isPackaged ? path.join(process.resourcesPath, "backend") : path.resolve(__dirname, "..", "..");
}

function resolvePython() {
  if (process.env.DIRAI_PYTHON) {
    return process.env.DIRAI_PYTHON;
  }
  const root = backendRoot();
  const venvCandidates =
    process.platform === "win32"
      ? [path.join(root, ".venv", "Scripts", "python.exe")]
      : [path.join(root, ".venv", "bin", "python")];
  for (const candidate of venvCandidates) {
    if (fs.existsSync(candidate)) {
      return candidate;
    }
  }
  return process.platform === "win32" ? "python" : "python3";
}

function redact(text, token) {
  if (!token) {
    return text;
  }
  return text.split(token).join("[redacted]");
}

function terminateChild(child) {
  if (!child || child.exitCode !== null) {
    return;
  }
  if (process.platform === "win32" && child.pid) {
    try {
      const killer = spawn("taskkill", ["/pid", String(child.pid), "/T", "/F"], {
        stdio: "ignore",
        windowsHide: true,
      });
      killer.on("error", () => {
        try {
          child.kill();
        } catch {
          // The process may have already exited.
        }
      });
      return;
    } catch {
      // Fall through to a direct kill below.
    }
  }
  try {
    child.kill();
  } catch {
    // The process may have already exited.
  }
}

function stopBackend() {
  const child = backend.child;
  backend.child = null;
  backend.connection = null;
  backend.starting = null;
  backend.token = null;
  backend.stderrTail = "";
  terminateChild(child);
}

function ensureBackend() {
  if (backend.connection) {
    return Promise.resolve(backend.connection);
  }
  if (backend.starting) {
    return backend.starting;
  }

  const token = crypto.randomBytes(24).toString("hex");
  const python = resolvePython();
  const root = backendRoot();
  const args = ["-m", "dir_ai.server", "--port", "0"];
  if (process.env.DIRAI_BACKEND_REAL !== "1") {
    args.push("--fake-llm");
  }

  backend.starting = new Promise((resolve, reject) => {
    let settled = false;
    let timer = null;

    const finishFailure = (message) => {
      if (settled) {
        return;
      }
      settled = true;
      if (timer) {
        clearTimeout(timer);
      }
      backend.starting = null;
      backend.token = null;
      backend.connection = null;
      reject(new Error(message));
    };

    let child;
    try {
      child = spawn(python, args, {
        cwd: root,
        env: {
          ...process.env,
          DIRAI_AUTH_TOKEN: token,
          PYTHONUNBUFFERED: "1",
          PYTHONIOENCODING: "utf-8",
        },
        stdio: ["ignore", "pipe", "pipe"],
        windowsHide: true,
      });
    } catch {
      finishFailure("Could not launch the local backend.");
      return;
    }

    backend.child = child;
    backend.token = token;
    backend.stderrTail = "";

    timer = setTimeout(() => {
      if (!settled) {
        const child = backend.child;
        finishFailure("The local backend did not start in time.");
        if (child) {
          terminateChild(child);
        }
      }
    }, 15_000);

    let stdoutBuffer = "";
    child.stdout.setEncoding("utf8");
    child.stdout.on("data", (chunk) => {
      stdoutBuffer += chunk;
      let newline = stdoutBuffer.indexOf("\n");
      while (newline >= 0) {
        const line = stdoutBuffer.slice(0, newline).replace(/\r$/, "");
        stdoutBuffer = stdoutBuffer.slice(newline + 1);
        const match = /^\[DIR-AI\] Listening on (ws:\/\/127\.0\.0\.1:\d+)$/.exec(line.trim());
        if (match && !settled) {
          settled = true;
          if (timer) {
            clearTimeout(timer);
          }
          backend.connection = { url: match[1], token };
          backend.starting = null;
          resolve(backend.connection);
        }
        newline = stdoutBuffer.indexOf("\n");
      }
    });

    child.stderr.setEncoding("utf8");
    child.stderr.on("data", (chunk) => {
      backend.stderrTail = redact(backend.stderrTail + chunk, token).slice(-4096);
    });

    child.on("error", () => {
      if (!settled) {
        finishFailure("Could not launch the local backend.");
      }
    });

    child.on("exit", (code) => {
      if (backend.child === child) {
        backend.child = null;
        backend.connection = null;
        backend.starting = null;
        backend.token = null;
      }
      if (!settled) {
        finishFailure(
          `The local backend stopped before it was ready${code === null ? "" : ` (exit ${code})`}.`,
        );
      }
    });
  });

  return backend.starting;
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1320,
    height: 840,
    minWidth: 980,
    minHeight: 640,
    title: "DIR-AI",
    backgroundColor: nativeTheme.shouldUseDarkColors ? "#10120f" : "#f3f1ea",
    show: false,
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: false,
    },
  });

  mainWindow.once("ready-to-show", () => {
    mainWindow?.show();
  });

  mainWindow.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  mainWindow.webContents.on("will-navigate", (event, url) => {
    const allowed = isDev && devServerUrl ? url.startsWith(devServerUrl) : false;
    if (!allowed) {
      event.preventDefault();
    }
  });

  if (isDev && devServerUrl) {
    mainWindow.loadURL(devServerUrl);
  } else {
    mainWindow.loadFile(path.join(__dirname, "..", "dist", "index.html"));
  }
}

function isTrustedSender(event) {
  const frame = event.senderFrame;
  if (!frame || typeof frame.url !== "string") {
    return false;
  }
  if (isDev) {
    return frame.url === devServerRoot || frame.url.startsWith(`${devServerRoot}/`);
  }
  return frame.url === rendererFileUrl;
}

function assertTrustedSender(event) {
  if (!isTrustedSender(event)) {
    throw new Error("Untrusted IPC sender.");
  }
}

app.whenReady().then(() => {
  app.setAppUserModelId("com.dir-ai.desktop");

  ipcMain.handle("dialog:select-workspace", async (event) => {
    assertTrustedSender(event);
    const parent = BrowserWindow.fromWebContents(event.sender) ?? mainWindow;
    const result = await dialog.showOpenDialog(parent, {
      title: "Select workspace",
      properties: ["openDirectory"],
    });
    if (result.canceled || result.filePaths.length === 0) {
      return null;
    }
    const selected = result.filePaths[0];
    return { path: selected, name: path.basename(selected) || selected };
  });

  ipcMain.handle("app:info", (event) => {
    assertTrustedSender(event);
    return {
      platform: process.platform,
      version: app.getVersion(),
      electron: process.versions.electron,
      chrome: process.versions.chrome,
      isPackaged: app.isPackaged,
    };
  });

  ipcMain.handle("backend:connection", async (event) => {
    assertTrustedSender(event);
    try {
      return await ensureBackend();
    } catch (error) {
      if (backend.stderrTail) {
        console.error(`[DIR-AI backend] ${backend.stderrTail.trim()}`);
        backend.stderrTail = "";
      }
      throw error instanceof Error ? error : new Error("The local backend could not be started.");
    }
  });

  createWindow();

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on("before-quit", () => {
  stopBackend();
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    app.quit();
  }
});
