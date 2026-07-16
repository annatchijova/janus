/**
 * DemoResultView — resultado del scoring para el flujo demo (?case=&user=).
 *
 * Renderiza directamente el SessionCreateResponse que devolvió
 * POST /sessions — sin llamadas adicionales y sin auth de admin.
 * El reporte narrado completo (5 secciones + LLM) pertenece al flujo
 * de participante (token) o a los endpoints de admin; la demo muestra
 * el resultado forense crudo del motor determinista.
 *
 * Ruta: src/components/report/DemoResultView.tsx
 */

import { useI18n } from "../../i18n";
import type { SessionCreateResponse } from "../../api/types";

interface Props {
  result: SessionCreateResponse;
}

const TIER_COLOR: Record<string, string> = {
  RESILIENT:         "#166534",
  OBSERVANT:         "#1D4ED8",
  UNCERTAIN:         "#92400E",
  REQUIRES_TRAINING: "#991B1B",
};

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div style={{
      display: "flex",
      justifyContent: "space-between",
      gap: "1rem",
      padding: "0.55rem 0",
      borderBottom: "1px solid #E5E7EB",
      fontSize: "0.85rem",
    }}>
      <span style={{ color: "#6B7280" }}>{label}</span>
      <span style={{ fontFamily: "var(--f-mono)", color: "#111827", textAlign: "right" }}>
        {value}
      </span>
    </div>
  );
}

export default function DemoResultView({ result }: Props) {
  const { locale } = useI18n();
  const es = locale === "es";
  const d = result.diucp;

  return (
    <div className="janus-fade" style={{
      minHeight: "100vh",
      // #FAFAFA fijo: --rpt-bg es blanco y la tarjeta también — el borde
      // de la tarjeta desaparecía sobre fondo blanco.
      background: "#FAFAFA",
      padding: "3rem 1rem",
      fontFamily: "var(--f-ui)",
    }}>
      <div style={{
        maxWidth: "560px",
        margin: "0 auto",
        background: "#FFFFFF",
        border: "1px solid #E5E7EB",
        borderRadius: "8px",
        padding: "2rem",
      }}>
        <div style={{
          fontSize: "0.65rem",
          fontFamily: "var(--f-mono)",
          color: "#9CA3AF",
          letterSpacing: "0.14em",
          textTransform: "uppercase",
          marginBottom: "0.4rem",
        }}>
          Janus · {es ? "Resultado de sesión (demo)" : "Session result (demo)"}
        </div>

        <h1 style={{
          fontFamily: "var(--f-doc)",
          fontSize: "1.4rem",
          fontWeight: 400,
          marginBottom: "1.25rem",
          color: "#111827",
        }}>
          {result.case_id}
        </h1>

        <div style={{
          display: "inline-block",
          padding: "0.3rem 0.75rem",
          borderRadius: "4px",
          background: `${TIER_COLOR[result.risk_tier] ?? "#374151"}14`,
          color: TIER_COLOR[result.risk_tier] ?? "#374151",
          fontFamily: "var(--f-mono)",
          fontSize: "0.78rem",
          marginBottom: "1.5rem",
        }}>
          {result.behavioral_profile} · {result.risk_tier}
        </div>

        <Row label={es ? "DIUCP compuesto" : "Composite DIUCP"} value={d.diucp} />
        <Row
          label={es ? "Profundidad de verificación (0–4)" : "Verification depth (0–4)"}
          value={String(d.verification_depth)}
        />
        <Row
          label={es ? "Seguridad de la acción (0–4)" : "Action safety (0–4)"}
          value={String(d.action_safety)}
        />
        <Row
          label={es ? "Sensibilidad al contexto" : "Context sensitivity"}
          value={d.context_sensitivity}
        />
        <Row
          label={es ? "Consistencia conductual" : "Behavioral consistency"}
          value={d.behavioral_consistency ?? (es ? "insuficiente historial" : "insufficient history")}
        />
        <Row
          label={es ? "Fallo silencioso del sistema" : "Silent system failure"}
          value={d.silent_system_failure ? (es ? "sí" : "yes") : "no"}
        />

        <div style={{
          marginTop: "1.5rem",
          fontSize: "0.68rem",
          fontFamily: "var(--f-mono)",
          color: "#9CA3AF",
          lineHeight: 1.8,
          wordBreak: "break-all",
        }}>
          trace_hash: {result.trace_hash}<br />
          engine: v{result.engine_version} · session: {result.session_id}
        </div>

        <div style={{
          marginTop: "1.25rem",
          padding: "0.75rem 1rem",
          background: "#F9FAFB",
          border: "1px solid #E5E7EB",
          borderRadius: "6px",
          fontSize: "0.78rem",
          color: "#6B7280",
          lineHeight: 1.6,
        }}>
          {es
            ? "El reporte narrado completo (5 secciones) se entrega en el flujo de participante con token, o vía los endpoints de administración."
            : "The full narrated report (5 sections) is delivered through the token participant flow, or via the admin endpoints."}
        </div>
      </div>
    </div>
  );
}
