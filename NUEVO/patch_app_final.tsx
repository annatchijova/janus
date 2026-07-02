/**
 * PATCH FINAL — App.tsx + config.py
 *
 * ─── 1. config.py ────────────────────────────────────────────────────────────
 * Agregar debajo de `admin_api_key: str = ""`:
 *
 *   # URL base del frontend (usada en assignments_api.py para generar token URLs)
 *   frontend_url: str = ""
 *
 * En producción: JANUS_FRONTEND_URL=https://tu-proyecto.web.app
 *
 *
 * ─── 2. main.py ──────────────────────────────────────────────────────────────
 * Agregar junto a los otros imports de routers:
 *
 *   from .api.v1 import assignments_api, sim_report
 *   app.include_router(assignments_api.router, prefix="/api/v1")
 *   app.include_router(sim_report.router, prefix="/api/v1")
 *
 * ORDEN IMPORTANTE: sim_report antes de sim_sessions para que
 * /sim/sessions/{id}/report no sea capturado por la ruta /sim/sessions.
 *
 *
 * ─── 3. App.tsx — readParams extendido ───────────────────────────────────────
 */

// REEMPLAZAR la función readParams() por esta versión:

function readParams(): {
  caseId: string | null;
  userId: string | null;
  lang: "es" | "en";
  token: string | null;      // entrada del participante
  view: string | null;       // "hr" | "admin"
  assignmentId: string | null;
  adminKey: string | null;
} {
  const p = new URLSearchParams(window.location.search);
  const lang = p.get("lang");
  return {
    caseId:       p.get("case"),
    userId:       p.get("user"),
    lang:         lang === "en" ? "en" : "es",
    token:        p.get("token"),
    view:         p.get("view"),
    assignmentId: p.get("assignment"),
    adminKey:     p.get("key"),
  };
}

/**
 * ─── 4. App.tsx — routing completo ───────────────────────────────────────────
 *
 * AGREGAR estos imports al inicio del archivo:
 *   import TokenFlow from "./components/token/TokenFlow";
 *   import AssignmentFlow from "./components/admin/AssignmentFlow";
 *   import HRDashboard from "./components/dashboard/HRDashboard";
 *
 * REEMPLAZAR el cuerpo del componente App() por:
 */

export default function App() {
  const { locale } = useI18n();
  const { caseId, userId, lang, token, view, assignmentId, adminKey } = readParams();

  useEffect(() => {
    setLocale(lang);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const [phase, setPhase] = useState<"welcome" | "simulation" | "report">("welcome");
  const [sessionId, setSessionId] = useState<string | null>(null);

  function handleLocaleToggle() {
    setLocale(locale === "es" ? "en" : "es");
  }

  return (
    <>
      <style>{JANUS_STYLES}</style>

      {/* Toggle de idioma — flotante */}
      <div style={{ position: "fixed", top: "1rem", right: "1rem", zIndex: 100 }}>
        <button className="janus-locale-btn" onClick={handleLocaleToggle}>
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
              onComplete={(sid) => { setSessionId(sid); setPhase("report"); }}
            />
          )}
          {phase === "report" && sessionId && (
            <ReportView sessionId={sessionId} caseId={caseId} />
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
