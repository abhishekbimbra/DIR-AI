const { app, BrowserWindow, dialog, ipcMain, nativeTheme } = require("electron");
const path = require("node:path");

const devServerUrl = process.env.VITE_DEV_SERVER_URL;
const isDev = !app.isPackaged && Boolean(devServerUrl);

let mainWindow = null;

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

app.whenReady().then(() => {
  app.setAppUserModelId("com.dir-ai.desktop");

  ipcMain.handle("dialog:select-workspace", async (event) => {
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

  ipcMain.handle("app:info", () => ({
    platform: process.platform,
    version: app.getVersion(),
    electron: process.versions.electron,
    chrome: process.versions.chrome,
    isPackaged: app.isPackaged,
  }));

  createWindow();

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    app.quit();
  }
});
