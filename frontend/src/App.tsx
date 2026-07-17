/**
 * App — máquina de estados de nivel superior.
 *
 * URL params:
 *   ?token=<uuid>                              — participante (via SimulationToken)
 *   ?view=hr&assignment=<id>&key=<admin_key>   — HR dashboard
 *   ?view=admin&key=<admin_key>                — gestión de assignments
 *   ?case=<case_id>&user=<user_id>             — demo/admin directo
 *   ?lang=es|en                                — opcional, default "es"
 */

import { useState } from "react";
import { useI18n, setLocale } from "./i18n";
import { JANUS_STYLES } from "./tokens";
import WelcomeView from "./components/welcome/WelcomeView";
import SimulationView from "./components/simulation/SimulationView";
import DemoResultView from "./components/report/DemoResultView";
import type { SessionCreateResponse } from "./api/types";
import TokenFlow from "./components/token/TokenFlow";
import AssignmentFlow from "./components/admin/AssignmentFlow";
import HRDashboard from "./components/dashboard/HRDashboard";

// `lang` NO se parsea acá — main.tsx lo aplica antes del primer render
// (setLocale) para evitar el parpadeo ES→EN; parsearlo también aquí
// quedaría como una segunda fuente de verdad muerta.
function readParams(): {
  caseId: string | null;
  userId: string | null;
  token: string | null;
  view: string | null;
  assignmentId: string | null;
  adminKey: string | null;
} {
  const p = new URLSearchParams(window.location.search);
  return {
    caseId:       p.get("case"),
    userId:       p.get("user"),
    token:        p.get("token"),
    view:         p.get("view"),
    assignmentId: p.get("assignment"),
    adminKey:     p.get("key"),
  };
}

export default function App() {
  const { locale } = useI18n();
  // El locale inicial de ?lang se aplica en main.tsx, antes del primer render.
  const { caseId, userId, token, view, assignmentId, adminKey } = readParams();

  const [phase, setPhase] = useState<"welcome" | "simulation" | "report">("welcome");
  const [result, setResult] = useState<SessionCreateResponse | null>(null);

  function handleLocaleToggle() {
    setLocale(locale === "es" ? "en" : "es");
  }

  return (
    <>
      <style>{JANUS_STYLES}</style>

      {/* Toggle de idioma — flotante */}
      <div style={{ position: "fixed", top: "1rem", right: "1rem", zIndex: 100 }}>
        <button
          className="janus-locale-btn"
          onClick={handleLocaleToggle}
          aria-label={locale === "es" ? "Switch to English" : "Cambiar a español"}
        >
          {locale === "es" ? "EN" : "ES"}
        </button>
      </div>

      {/* ── Participante: entrada por token ─────────────────────────────── */}
      {token && <TokenFlow token={token} />}

      {/* ── HR: dashboard de resultados ─────────────────────────────────── */}
      {!token && view === "hr" && assignmentId && adminKey && (
        <HRDashboard assignmentId={assignmentId} adminKey={adminKey} />
      )}

      {/* ── Admin: gestión de assignments ────────────────────────────────── */}
      {!token && view === "admin" && adminKey && (
        <AssignmentFlow adminKey={adminKey} />
      )}

      {/* ── Flujo de simulación (admin/demo) ─────────────────────────────── */}
      {!token && !view && caseId && userId && (
        <>
          {phase === "welcome" && (
            <WelcomeView onStart={() => setPhase("simulation")} />
          )}
          {phase === "simulation" && (
            <SimulationView
              caseId={caseId}
              userId={userId}
              onComplete={(resp) => { setResult(resp); setPhase("report"); }}
            />
          )}
          {phase === "report" && result && (
            <DemoResultView result={result} />
          )}
        </>
      )}

      {/* ── Fallback: parámetros faltantes ─────────────────────────────────── */}
      {!token && !view && (!caseId || !userId) && (
        <div style={{ padding: "2rem", fontFamily: "var(--f-mono)", fontSize: "0.85rem", color: "#374151" }}>
          <p style={{ fontWeight: 500, marginBottom: "0.75rem" }}>Janus</p>
          <p>Participante: <code>?token=&lt;uuid&gt;</code></p>
          <p>HR Dashboard: <code>?view=hr&amp;assignment=&lt;id&gt;&amp;key=&lt;admin_key&gt;</code></p>
          <p>Admin: <code>?view=admin&amp;key=&lt;admin_key&gt;</code></p>
          <p>Demo: <code>?case=&lt;case_id&gt;&amp;user=&lt;user_id&gt;</code></p>
        </div>
      )}
    </>
  );
}
