/**
 * App — top-level state machine.
 *
 * Phase transitions:
 *   simulation → (onComplete) → report
 *
 * URL parameters:
 *   ?case=<case_id>   — required
 *   ?user=<user_id>   — required (UUID of the participant)
 *   ?lang=es|en       — optional, default "es"
 */

import { useState, useEffect } from "react";
import { useI18n, setLocale } from "./i18n";
import SimulationView from "./components/simulation/SimulationView";
import ReportView from "./components/report/ReportView";

type Phase = "simulation" | "report";

function readParams(): {
  caseId: string | null;
  userId: string | null;
  lang: "es" | "en";
} {
  const p = new URLSearchParams(window.location.search);
  const lang = p.get("lang");
  return {
    caseId: p.get("case"),
    userId: p.get("user"),
    lang: lang === "en" ? "en" : "es",
  };
}

export default function App() {
  const { locale, t } = useI18n();
  const [phase, setPhase] = useState<Phase>("simulation");
  const [sessionId, setSessionId] = useState<string | null>(null);

  const { caseId, userId, lang } = readParams();

  // Apply lang from URL once on mount.
  useEffect(() => {
    setLocale(lang);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  if (!caseId || !userId) {
    return (
      <div style={{ padding: "2rem", fontFamily: "monospace" }}>
        <p>
          <strong>Janus — Simulador</strong>
        </p>
        <p>Parámetros requeridos en la URL:</p>
        <pre>?case=&lt;case_id&gt;&amp;user=&lt;user_id&gt;</pre>
        <p>Opcional: <code>&amp;lang=en</code></p>
      </div>
    );
  }

  function handleSimulationComplete(sid: string) {
    setSessionId(sid);
    setPhase("report");
  }

  function handleLocaleToggle() {
    setLocale(locale === "es" ? "en" : "es");
  }

  return (
    <div style={{ maxWidth: "800px", margin: "0 auto", padding: "1.5rem", fontFamily: "sans-serif" }}>
      <header style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "1.5rem" }}>
        <h1 style={{ margin: 0, fontSize: "1.25rem" }}>
          Janus — {t(phase === "simulation" ? "simulation.title" : "report.title")}
        </h1>
        <button onClick={handleLocaleToggle} style={{ fontSize: "0.85rem", cursor: "pointer" }}>
          {locale === "es" ? "EN" : "ES"}
        </button>
      </header>

      {phase === "simulation" && (
        <SimulationView
          caseId={caseId}
          userId={userId}
          onComplete={handleSimulationComplete}
        />
      )}

      {phase === "report" && sessionId && (
        <ReportView sessionId={sessionId} />
      )}
    </div>
  );
}
