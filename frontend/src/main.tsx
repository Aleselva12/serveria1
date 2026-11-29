import React from "react";
import ReactDOM from "react-dom/client";
import AuthGate from "./components/AuthGate";
import "./style.css";
import "./v2-theme.css";
import "./studio.css";
import { registerPwa } from "./services/pwa";
import { initializeTheme } from "./services/themePreferences";

initializeTheme();
registerPwa();

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <AuthGate />
  </React.StrictMode>,
);
