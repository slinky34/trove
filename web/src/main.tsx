import React from "react";
import ReactDOM from "react-dom/client";
import { HashRouter } from "react-router-dom";

import "@fontsource-variable/inter";

import App from "./App";
import { applyTheme } from "./lib/theme";
import "./styles.css";
import "./music.css";

applyTheme();

// HashRouter, not BrowserRouter: Trove is commonly served under a subpath by a
// reverse proxy, and hash routing works there without extra configuration.
ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <HashRouter>
      <App />
    </HashRouter>
  </React.StrictMode>,
);
