import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import AppRedesign from "./AppRedesign";
import AppErrorBoundary from "./app/AppErrorBoundary";
import "./styles.css";
import "./styles/theme.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AppErrorBoundary><AppRedesign /></AppErrorBoundary>
  </StrictMode>,
);
