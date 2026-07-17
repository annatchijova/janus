import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { setLocale } from "./i18n";
import App from "./App";

// Fijar el locale ANTES del primer render — evita el parpadeo ES→EN
// cuando la URL trae ?lang=en.
const langParam = new URLSearchParams(window.location.search).get("lang");
setLocale(langParam === "en" ? "en" : "es");

const root = document.getElementById("root");
if (!root) throw new Error("No #root element found");

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
