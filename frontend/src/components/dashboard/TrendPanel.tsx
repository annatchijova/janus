/**
 * TrendPanel — evolución de la empresa entre assignments.
 *
 * GET /api/v1/insights/trends: un punto por assignment (orden cronológico)
 * con las tasas agregadas de cohorte. Responde la pregunta que justifica
 * repetir la medición: ¿mejoró el proceso después del refuerzo?
 *
 * Los assignments sin cohorte mínima aparecen sin métricas (solo
 * participación) — misma guardia de privacidad que el resto.
 *
 * Ruta: src/components/dashboard/TrendPanel.tsx
 */

import { useState } from "react";
import { useI18n } from "../../i18n";

interface TrendPoint {
  assignment_id: string;
  assignment_name: string;
  created_at: string;
  sessions_scored: number;
  cohort_meets_minimum: boolean;
  fall_rate: string;
  over_reaction_rate: string;
  paralysis_rate: string;
  silence_gap_rate: string;
  avg_diucp: string;
  avg_verification_depth: string;
}

interface TrendsData {
  company_assignments: number;
  points: TrendPoint[];
}

interface Props {
  adminKey: string;
  currentAssignmentId: string;
}

type PanelState =
  | { phase: "idle" }
  | { phase: "loading" }
  | { phase: "ready"; data: TrendsData }
  | { phase: "error"; message: string };

function pct(rate: string): string {
  return `${Math.round(Number(rate) * 100)}%`;
}

/** Flecha de tendencia vs punto anterior. lowerIsBetter para tasas de riesgo. */
function delta(curr: string, prev: string | null, lowerIsBetter: boolean): string {
  if (prev === null) return "";
  const d = Number(curr) - Number(prev);
  if (Math.abs(d) < 0.005) return " ·";
  const improved = lowerIsBetter ? d < 0 : d > 0;
  return improved ? " ↓" : " ↑";
}

export default function TrendPanel({ adminKey, currentAssignmentId }: Props) {
  const { t } = useI18n();
  const [state, setState] = useState<PanelState>({ phase: "idle" });

  async function load() {
    setState({ phase: "loading" });
    try {
      const res = await fetch("/api/v1/insights/trends", {
        headers: { Authorization: `Bearer ${adminKey}` },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail ?? `HTTP ${res.status}`);
      }
      setState({ phase: "ready", data: (await res.json()) as TrendsData });
    } catch (err) {
      setState({ phase: "error", message: String((err as Error).message) });
    }
  }

  return (
    <div style={{ marginTop: "2rem" }}>
      <hr style={{ border: "none", borderTop: "1px solid #E5E7EB", margin: "1.5rem 0" }} />

      <div style={{
        fontSize: "0.68rem",
        fontFamily: "var(--f-mono)",
        color: "#6B7280",
        letterSpacing: "0.1em",
        textTransform: "uppercase",
        marginBottom: "0.75rem",
      }}>
        {t("dashboard.trend.title")}
      </div>

      {state.phase === "idle" && (
        <button onClick={load} style={{
          background: "#FFFFFF",
          color: "#374151",
          border: "1px solid #D1D5DB",
          borderRadius: "6px",
          padding: "0.45rem 1rem",
          fontSize: "0.8rem",
          fontFamily: "var(--f-ui)",
          cursor: "pointer",
        }}>
          {t("dashboard.trend.load")}
        </button>
      )}

      {state.phase === "loading" && (
        <div style={{ fontSize: "0.8rem", fontFamily: "var(--f-mono)", color: "#9CA3AF" }}>
          …
        </div>
      )}

      {state.phase === "error" && (
        <div style={{ fontSize: "0.83rem", fontFamily: "var(--f-mono)", color: "#B91C1C" }}>
          {state.message}
        </div>
      )}

      {state.phase === "ready" && state.data.points.length < 2 && (
        <div style={{ fontSize: "0.85rem", color: "#6B7280", lineHeight: 1.6 }}>
          {t("dashboard.trend.need_two", { count: String(state.data.points.length) })}
        </div>
      )}

      {state.phase === "ready" && state.data.points.length >= 2 && (
        <div style={{ overflowX: "auto" }}>
          <table style={{
            width: "100%",
            borderCollapse: "collapse",
            fontSize: "0.8rem",
            fontFamily: "var(--f-ui)",
          }}>
            <thead>
              <tr style={{ borderBottom: "2px solid #E5E7EB", textAlign: "left" }}>
                {[
                  t("dashboard.trend.col_assignment"),
                  t("dashboard.trend.col_sessions"),
                  t("dashboard.trend.col_fall"),
                  t("dashboard.trend.col_over_reaction"),
                  t("dashboard.trend.col_silence"),
                  t("dashboard.trend.col_diucp"),
                ].map((h) => (
                  <th key={h} style={{
                    padding: "0.5rem 0.75rem",
                    color: "#6B7280",
                    fontWeight: 500,
                    fontSize: "0.72rem",
                    fontFamily: "var(--f-mono)",
                    textTransform: "uppercase",
                    letterSpacing: "0.06em",
                  }}>
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {state.data.points.map((p, i) => {
                const prev = i > 0 && state.data.points[i - 1].cohort_meets_minimum
                  ? state.data.points[i - 1]
                  : null;
                const isCurrent = p.assignment_id === currentAssignmentId;
                return (
                  <tr key={p.assignment_id} style={{
                    borderBottom: "1px solid #F3F4F6",
                    background: isCurrent ? "#F9FAFB" : "transparent",
                  }}>
                    <td style={{ padding: "0.55rem 0.75rem", color: "#111827" }}>
                      {p.assignment_name}{isCurrent ? " ←" : ""}
                    </td>
                    <td style={{ padding: "0.55rem 0.75rem", fontFamily: "var(--f-mono)" }}>
                      {p.sessions_scored}
                    </td>
                    {p.cohort_meets_minimum ? (
                      <>
                        <td style={{ padding: "0.55rem 0.75rem", fontFamily: "var(--f-mono)", color: "#991B1B" }}>
                          {pct(p.fall_rate)}{delta(p.fall_rate, prev?.fall_rate ?? null, true)}
                        </td>
                        <td style={{ padding: "0.55rem 0.75rem", fontFamily: "var(--f-mono)", color: "#92400E" }}>
                          {pct(p.over_reaction_rate)}{delta(p.over_reaction_rate, prev?.over_reaction_rate ?? null, true)}
                        </td>
                        <td style={{ padding: "0.55rem 0.75rem", fontFamily: "var(--f-mono)", color: "#1D4ED8" }}>
                          {pct(p.silence_gap_rate)}{delta(p.silence_gap_rate, prev?.silence_gap_rate ?? null, true)}
                        </td>
                        <td style={{ padding: "0.55rem 0.75rem", fontFamily: "var(--f-mono)", color: "#111827" }}>
                          {Number(p.avg_diucp).toFixed(2)}{delta(p.avg_diucp, prev?.avg_diucp ?? null, false)}
                        </td>
                      </>
                    ) : (
                      <td colSpan={4} style={{
                        padding: "0.55rem 0.75rem",
                        color: "#9CA3AF",
                        fontSize: "0.75rem",
                      }}>
                        {t("dashboard.trend.cohort_insufficient")}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
          <div style={{
            marginTop: "0.5rem",
            fontSize: "0.68rem",
            fontFamily: "var(--f-mono)",
            color: "#9CA3AF",
          }}>
            {t("dashboard.trend.legend")}
          </div>
        </div>
      )}
    </div>
  );
}
