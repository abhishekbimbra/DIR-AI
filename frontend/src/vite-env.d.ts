/// <reference types="vite/client" />

import type { DirAiBridge } from "./types";

declare global {
  interface Window {
    dirAi?: DirAiBridge;
  }
}

export {};
