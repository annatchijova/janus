/**
 * App — máquina de estados de nivel superior.
 *
 * Fases:
 *   welcome → simulation → report
 *
 * URL params:
 *   ?case=<case_id>   — requerido
 *   ?user=<user_id>   — requerido (UUID del participante)
 *   ?lang=es|en       — opcional, default "es"
 *
 * NOTA: El toggle de idioma es visible en todas las fases (botón flotante).
 */

import { useState, useEffect } from "react";
import { useI18n, setLocale } from "./i18n";
import { JANUS_STYLES } from "./tokens";
import WelcomeView from "./components/welcome/WelcomeView";
import SimulationView from "./components/simulation/SimulationView";
import ReportView from "./components/report/ReportView";

type Phase = "welcome" | "simulation" | "report";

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
  const { locale } = useI18n();
  const [phase, setPhase] = useState<Phase>("welcome");
  const [sessionId, setSessionId] = useState<string | null>(null);

  const { caseId, userId, lang } = readParams();

  useEffect(() => {
    setLocale(lang);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Params requeridos: mostrar error claro antes de llegar a la simulación.
  if (!caseId || !userId) {
    return (
      <>
        <style>{JANUS_STYLES}</style>
        <div style={{
          padding: "2rem",
          fontFamily: "var(--f-mono)",
          fontSize: "0.85rem",
          color: "#374151",
        }}>
          <p style={{ fontWeight: 500, marginBottom: "0.5rem" }}>Janus — Parámetros faltantes</p>
          <pre style={{
            background: "#F3F4F6",
            padding: "0.75rem",
            borderRadius: "4px",
            fontSize: "0.8rem",
          }}>
            ?case=&lt;case_id&gt;&amp;user=&lt;user_id&gt;
          </pre>
          <p style={{ marginTop: "0.5rem", color: "#6B7280" }}>
            Opcional: <code>&amp;lang=en</code>
          </p>
        </div>
      </>
    );
  }

  function handleStart() {
    setPhase("simulation");
  }

  function handleSimulationComplete(sid: string) {
    setSessionId(sid);
    setPhase("report");
  }

  function handleLocaleToggle() {
    setLocale(locale === "es" ? "en" : "es");
  }

  return (
    <>
      <style>{JANUS_STYLES}</style>

      {/* Toggle de idioma — flotante, siempre visible */}
      <div style={{
        position: "fixed",
        top: "1rem",
        right: "1rem",
        zIndex: 100,
      }}>
        <button
          className="janus-locale-btn"
          onClick={handleLocaleToggle}
          aria-label={locale === "es" ? "Switch to English" : "Cambiar a Español"}
        >
          {locale === "es" ? "EN" : "ES"}
        </button>
      </div>

      {phase === "welcome" && (
        <WelcomeView onStart={handleStart} />
      )}

      {phase === "simulation" && (
        <SimulationView
          caseId={caseId}
          userId={userId}
          onComplete={handleSimulationComplete}
        />
      )}

      {phase === "report" && sessionId && (
        <ReportView sessionId={sessionId} caseId={caseId} />
      )}
    </>
  );
}
