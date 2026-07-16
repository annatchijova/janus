/**
 * HRDashboard — métricas agregadas para el administrador de HR.
 *
 * Acceso: ?assignment=<id>&view=hr
 * Auth: el admin_api_key se pasa como ?key=<key> o desde localStorage.
 *
 * Nunca muestra datos individuales. Aplica el mismo guardia de cohort
 * mínimo que el backend (5 sesiones mínimo para mostrar métricas).
 *
 * Métricas clave:
 *   - Distribución de perfiles conductuales
 *   - Brecha de silencio (el diferenciador de Janus)
 *   - Índice DIUCP promedio
 *   - Desglose por caso
 *
 * Ruta: src/components/dashboard/HRDashboard.tsx
 */

import { useState, useEffect } from "react";
import OrgReportPanel from "./OrgReportPanel";
import TrendPanel from "./TrendPanel";
import { LoadingScreen, ErrorScreen } from "../common/Status";
import { useI18n } from "../../i18n";

// ─── Tipos ────────────────────────────────────────────────────────────────────

interface CaseInsight {
  case_id: string;
  sessions_count: number;
  profile_distribution: Record<string, number>;
  avg_diucp: string;
  fall_rate: string;
  silence_gap_count: number;
  silence_gap_rate: string;
}

interface InsightsData {
  assignment_id: string;
  assignment_name: string;
  tokens_issued: number;
  tokens_redeemed: number;
  tokens_completed: number;
  sessions_scored: number;
  cohort_meets_minimum: boolean;
  cohort_min_size: number;
  profile_distribution: Record<string, number>;
  risk_tier_distribution: Record<string, number>;
  avg_diucp: string;
  avg_verification_depth: string;
  silence_gap_count: number;
  silence_gap_rate: string;
  case_insights: CaseInsight[];
}

// ─── Colores semánticos (marcas de gráfico) ───────────────────────────────────
// Paleta validada para visión con daltonismo (deutan/protan/tritan):
// verde #15803D y ámbar #D97706 se separan del rojo #991B1B por luminosidad.
// Los pares en banda 6–8 ΔE quedan cubiertos por codificación secundaria
// (gaps de 2px entre segmentos + leyenda con etiqueta y conteo).
// No usar estos tonos como color de TEXTO (contraste <4.5:1 en claros).

const PROFILE_COLOR: Record<string, string> = {
  VERIFICA:            "#15803D",
  CORRECTO_SILENCIOSO: "#1D4ED8",
  COMPROMETIDO:        "#991B1B",
  SOBRE_REACCION:      "#D97706",
};

const PROFILE_KEYS = [
  "VERIFICA",
  "CORRECTO_SILENCIOSO",
  "COMPROMETIDO",
  "SOBRE_REACCION",
] as const;

const TIER_COLOR: Record<string, string> = {
  RESILIENT:         "#15803D",
  OBSERVANT:         "#1D4ED8",
  UNCERTAIN:         "#D97706",
  REQUIRES_TRAINING: "#991B1B",
};

// ─── Helpers ──────────────────────────────────────────────────────────────────

function pct(value: string | number, total: number): number {
  if (total === 0) return 0;
  return Math.round((Number(value) / total) * 100);
}

function fmtRate(rate: string): string {
  return `${Math.round(Number(rate) * 100)}%`;
}

function fmtDiucp(diucp: string): string {
  return Number(diucp).toFixed(2);
}

// ─── Componentes ──────────────────────────────────────────────────────────────

function MetricCard({
  label,
  value,
  sub,
  accent = false,
}: {
  label: string;
  value: string;
  sub?: string;
  accent?: boolean;
}) {
  return (
    <div style={{
      background: accent ? "#1B3A6B" : "#F8FAFC",
      border: `1px solid ${accent ? "#1B3A6B" : "#E5E7EB"}`,
      borderRadius: "6px",
      padding: "1.25rem",
    }}>
      <div style={{
        fontSize: "0.68rem",
        fontFamily: "var(--f-mono)",
        letterSpacing: "0.1em",
        textTransform: "uppercase",
        color: accent ? "rgba(255,255,255,0.55)" : "#9CA3AF",
        marginBottom: "0.4rem",
      }}>
        {label}
      </div>
      <div style={{
        fontSize: "2rem",
        fontWeight: 700,
        color: accent ? "#FFFFFF" : "#111827",
        fontFamily: "var(--f-mono)",
        lineHeight: 1.1,
      }}>
        {value}
      </div>
      {sub && (
        <div style={{
          fontSize: "0.78rem",
          color: accent ? "rgba(255,255,255,0.6)" : "#6B7280",
          marginTop: "0.3rem",
          fontFamily: "var(--f-ui)",
        }}>
          {sub}
        </div>
      )}
    </div>
  );
}

function DistributionBar({
  label,
  distribution,
  total,
  colorMap,
  labelMap,
}: {
  label: string;
  distribution: Record<string, number>;
  total: number;
  colorMap: Record<string, string>;
  labelMap?: Record<string, string>;
}) {
  const entries = Object.entries(distribution)
    .filter(([, n]) => n > 0)
    .sort(([, a], [, b]) => b - a);

  return (
    <div style={{ marginBottom: "1.5rem" }}>
      <div style={{
        fontSize: "0.72rem",
        fontFamily: "var(--f-mono)",
        color: "#9CA3AF",
        letterSpacing: "0.08em",
        textTransform: "uppercase",
        marginBottom: "0.75rem",
      }}>
        {label}
      </div>

      {/* Barra apilada — gap de 2px entre segmentos (separación que no
          depende del color) y anchos proporcionales exactos vía flexGrow. */}
      <div
        role="img"
        aria-label={entries
          .map(([key, n]) => `${labelMap?.[key] ?? key}: ${n} (${pct(n, total)}%)`)
          .join(", ")}
        style={{
          display: "flex",
          gap: "2px",
          height: "8px",
          borderRadius: "4px",
          overflow: "hidden",
          marginBottom: "0.75rem",
          background: "#F3F4F6",
        }}
      >
        {entries.map(([key, n]) => (
          <div
            key={key}
            style={{
              flexGrow: n,
              flexBasis: 0,
              borderRadius: "2px",
              background: colorMap[key] ?? "#9CA3AF",
            }}
            title={`${labelMap?.[key] ?? key}: ${n}`}
          />
        ))}
      </div>

      {/* Leyenda */}
      <div style={{
        display: "flex",
        flexWrap: "wrap",
        gap: "0.75rem 1.25rem",
      }}>
        {entries.map(([key, n]) => (
          <div key={key} style={{
            display: "flex",
            alignItems: "center",
            gap: "0.4rem",
            fontSize: "0.82rem",
            fontFamily: "var(--f-ui)",
            color: "#374151",
          }}>
            <span style={{
              width: "10px",
              height: "10px",
              borderRadius: "2px",
              background: colorMap[key] ?? "#9CA3AF",
              flexShrink: 0,
            }} />
            <span style={{ fontWeight: 500 }}>
              {labelMap?.[key] ?? key}
            </span>
            <span style={{ color: "#9CA3AF" }}>
              {n} ({pct(n, total)}%)
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

function CaseTable({ cases }: { cases: CaseInsight[] }) {
  const { t } = useI18n();

  return (
    <div>
      <div style={{
        fontSize: "0.72rem",
        fontFamily: "var(--f-mono)",
        color: "#9CA3AF",
        letterSpacing: "0.08em",
        textTransform: "uppercase",
        marginBottom: "0.75rem",
      }}>
        {t("dashboard.caseTable.title")}
      </div>

      <div style={{ overflowX: "auto" }}>
        <table style={{
          width: "100%",
          borderCollapse: "collapse",
          fontSize: "0.85rem",
          fontFamily: "var(--f-ui)",
        }}>
          <thead>
            <tr style={{ borderBottom: "2px solid #E5E7EB" }}>
              {[
                t("dashboard.caseTable.col_case"),
                t("dashboard.caseTable.col_participants"),
                t("dashboard.caseTable.col_avg_diucp"),
                t("dashboard.caseTable.col_fall_rate"),
                t("dashboard.caseTable.col_silence_gap"),
              ].map(h => (
                <th key={h} style={{
                  padding: "0.5rem 0.75rem",
                  textAlign: "left",
                  fontSize: "0.72rem",
                  fontFamily: "var(--f-mono)",
                  color: "#9CA3AF",
                  letterSpacing: "0.06em",
                  textTransform: "uppercase",
                  fontWeight: 500,
                }}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {cases.map((c) => {
              const fallPct = Math.round(Number(c.fall_rate) * 100);
              const silPct  = Math.round(Number(c.silence_gap_rate) * 100);
              return (
                <tr key={c.case_id} style={{
                  borderBottom: "1px solid #F3F4F6",
                }}>
                  <td style={{
                    padding: "0.7rem 0.75rem",
                    fontFamily: "var(--f-mono)",
                    fontSize: "0.8rem",
                    color: "#1B3A6B",
                    fontWeight: 500,
                  }}>
                    {c.case_id}
                  </td>
                  <td style={{ padding: "0.7rem 0.75rem", color: "#374151" }}>
                    {c.sessions_count}
                  </td>
                  <td style={{
                    padding: "0.7rem 0.75rem",
                    fontFamily: "var(--f-mono)",
                    color: "#374151",
                  }}>
                    {fmtDiucp(c.avg_diucp)}
                  </td>
                  <td style={{ padding: "0.7rem 0.75rem" }}>
                    <span style={{
                      color: fallPct >= 40 ? "#991B1B" : fallPct >= 20 ? "#92400E" : "#166534",
                      fontWeight: fallPct >= 40 ? 600 : 400,
                      fontFamily: "var(--f-mono)",
                    }}>
                      {fallPct}%
                    </span>
                  </td>
                  <td style={{ padding: "0.7rem 0.75rem" }}>
                    <span style={{
                      color: silPct >= 40 ? "#1D4ED8" : "#374151",
                      fontFamily: "var(--f-mono)",
                    }}>
                      {silPct}% ({c.silence_gap_count})
                    </span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ─── HRDashboard ──────────────────────────────────────────────────────────────

interface Props {
  assignmentId: string;
  adminKey: string;
}

type DashState =
  | { phase: "loading" }
  | { phase: "ready"; data: InsightsData }
  | { phase: "error"; message: string };

export default function HRDashboard({ assignmentId, adminKey }: Props) {
  const { t } = useI18n();
  const [state, setState] = useState<DashState>({ phase: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setState({ phase: "loading" });

    fetch(`/api/v1/assignments/${assignmentId}/insights`, {
      headers: { Authorization: `Bearer ${adminKey}` },
    })
      .then(async (res) => {
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail ?? `HTTP ${res.status}`);
        }
        return res.json() as Promise<InsightsData>;
      })
      .then((data) => {
        if (!cancelled) setState({ phase: "ready", data });
      })
      .catch((err) => {
        if (!cancelled) setState({ phase: "error", message: String(err.message) });
      });

    return () => { cancelled = true; };
  }, [assignmentId, adminKey, attempt]);

  if (state.phase === "loading") {
    return <LoadingScreen />;
  }

  if (state.phase === "error") {
    return (
      <ErrorScreen
        message={state.message}
        onRetry={() => setAttempt((n) => n + 1)}
      />
    );
  }

  const { data } = state;
  const totalProfiles = Object.values(data.profile_distribution).reduce((a, b) => a + b, 0);
  const totalTiers    = Object.values(data.risk_tier_distribution).reduce((a, b) => a + b, 0);

  const profileLabel: Record<string, string> = Object.fromEntries(
    PROFILE_KEYS.map((key) => [key, t(`dashboard.profiles.${key}`)]),
  );

  return (
    <div style={{
      minHeight: "100vh",
      background: "#FAFAFA",
      fontFamily: "var(--f-ui)",
    }} className="janus-fade">

      {/* ── Header ─────────────────────────────────────────────────────── */}
      <div style={{
        background: "var(--rpt-navy)",
        padding: "2rem 1.5rem",
      }}>
        <div style={{ maxWidth: "900px", margin: "0 auto" }}>
          <div style={{
            fontSize: "0.65rem",
            fontFamily: "var(--f-mono)",
            color: "rgba(255,255,255,0.45)",
            letterSpacing: "0.16em",
            textTransform: "uppercase",
            marginBottom: "0.5rem",
          }}>
            {t("dashboard.hr.eyebrow")}
          </div>
          <h1 style={{
            fontFamily: "var(--f-doc)",
            fontSize: "1.75rem",
            fontWeight: 400,
            color: "#FFFFFF",
            marginBottom: "0.25rem",
          }}>
            {data.assignment_name}
          </h1>
          <div style={{
            fontSize: "0.78rem",
            color: "rgba(255,255,255,0.5)",
            fontFamily: "var(--f-mono)",
          }}>
            {data.assignment_id}
          </div>
        </div>
      </div>

      {/* ── Cuerpo ─────────────────────────────────────────────────────── */}
      <div style={{
        maxWidth: "900px",
        margin: "0 auto",
        padding: "2rem 1.5rem 4rem",
      }}>

        {/* Participación */}
        <div style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
          gap: "0.75rem",
          marginBottom: "2rem",
        }}>
          <MetricCard label={t("dashboard.hr.metric_invitations")} value={String(data.tokens_issued)} />
          <MetricCard label={t("dashboard.hr.metric_completed")} value={String(data.tokens_completed)}
            sub={t("dashboard.hr.metric_completed_sub", { pct: String(pct(data.tokens_completed, data.tokens_issued)) })} />
          <MetricCard label={t("dashboard.hr.metric_avg_diucp")} value={fmtDiucp(data.avg_diucp)}
            sub={t("dashboard.hr.metric_avg_diucp_sub")} accent />
          <MetricCard
            label={t("dashboard.hr.metric_avg_verification")}
            value={Number(data.avg_verification_depth).toFixed(1)}
            sub={t("dashboard.hr.metric_avg_verification_sub")}
          />
        </div>

        {/* Guardia de cohort */}
        {!data.cohort_meets_minimum && (
          <div style={{
            background: "#FFFBEB",
            border: "1px solid #FDE68A",
            borderRadius: "6px",
            padding: "1rem 1.25rem",
            marginBottom: "1.5rem",
            fontSize: "0.88rem",
            color: "#92400E",
            fontFamily: "var(--f-ui)",
          }}>
            {t("dashboard.hr.cohort_guard", {
              min: String(data.cohort_min_size),
              current: String(data.sessions_scored),
            })}
          </div>
        )}

        {data.cohort_meets_minimum && (
          <>
            {/* Brecha de silencio — métrica diferenciadora */}
            <div style={{
              background: "#EFF6FF",
              border: "1px solid #BFDBFE",
              borderRadius: "6px",
              padding: "1.25rem 1.5rem",
              marginBottom: "2rem",
              display: "flex",
              gap: "1rem 1.5rem",
              alignItems: "flex-start",
              flexWrap: "wrap",
            }}>
              <div>
                <div style={{
                  fontSize: "0.68rem",
                  fontFamily: "var(--f-mono)",
                  color: "#1D4ED8",
                  letterSpacing: "0.1em",
                  textTransform: "uppercase",
                  marginBottom: "0.3rem",
                }}>
                  {t("dashboard.hr.silence_gap_title")}
                </div>
                <div style={{
                  fontSize: "2.25rem",
                  fontWeight: 700,
                  color: "#1D4ED8",
                  fontFamily: "var(--f-mono)",
                  lineHeight: 1,
                }}>
                  {fmtRate(data.silence_gap_rate)}
                </div>
              </div>
              <div style={{
                fontSize: "0.88rem",
                color: "#374151",
                lineHeight: 1.65,
                flex: 1,
              }}>
                <strong style={{ color: "#111827" }}>
                  {t("dashboard.hr.silence_gap_strong", { count: String(data.silence_gap_count) })}
                </strong>{" "}
                {t("dashboard.hr.silence_gap_body")}
              </div>
            </div>

            <hr style={{ border: "none", borderTop: "1px solid #E5E7EB", margin: "1.5rem 0" }} />

            {/* Distribuciones */}
            <DistributionBar
              label={t("dashboard.hr.profile_distribution")}
              distribution={data.profile_distribution}
              total={totalProfiles}
              colorMap={PROFILE_COLOR}
              labelMap={profileLabel}
            />

            <DistributionBar
              label={t("dashboard.hr.tier_distribution")}
              distribution={data.risk_tier_distribution}
              total={totalTiers}
              colorMap={TIER_COLOR}
            />

            <hr style={{ border: "none", borderTop: "1px solid #E5E7EB", margin: "1.5rem 0" }} />

            {/* Desglose por caso */}
            {data.case_insights.length > 0 && (
              <CaseTable cases={data.case_insights} />
            )}

            {/* Evolución entre evaluaciones de la empresa */}
            <TrendPanel adminKey={adminKey} currentAssignmentId={assignmentId} />

            {/* Informe narrativo (borrador LLM sobre métricas deterministas) */}
            <OrgReportPanel assignmentId={assignmentId} adminKey={adminKey} />
          </>
        )}

        {/* Footer */}
        <div style={{
          fontSize: "0.7rem",
          color: "#9CA3AF",
          fontFamily: "var(--f-mono)",
          borderTop: "1px solid #E5E7EB",
          paddingTop: "1.5rem",
          marginTop: "2rem",
          lineHeight: 1.9,
        }}>
          {t("dashboard.hr.footer_privacy")}<br />
          {t("dashboard.hr.footer_cohort", { min: String(data.cohort_min_size) })}
        </div>
      </div>
    </div>
  );
}
