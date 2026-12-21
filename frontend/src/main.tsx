import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/instrument-sans";
import "@fontsource/instrument-serif/400.css";
import "@fontsource/instrument-serif/400-italic.css";
import "@fontsource-variable/geist-mono";
import App from "./App";
import { applyTheme, getInitialTheme } from "./lib/theme";
import "./styles.css";

// Apply the stored or system theme before the first paint to avoid a flash.
applyTheme(getInitialTheme());

const container = document.getElementById("root");
if (!container) {
  throw new Error("Missing #root element");
}

createRoot(container).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
