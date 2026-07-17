/**
 * OrgReportPanel — informe organizacional narrado, dentro del HRDashboard.
 *
 * GET /api/v1/assignments/{id}/org-report (misma auth que insights).
 * El texto es un BORRADOR generado por LLM sobre métricas deterministas:
 * el panel lo deja leer, alternar ES/EN y copiarlo para revisión humana
 * antes de compartirlo. Nunca contiene datos individuales.
 *
 * Ruta: src/components/dashboard/OrgReportPanel.tsx
 */

import { useState } from "react";
import { useI18n } from "../../i18n";

// ─── Tipos ────────────────────────────────────────────────────────────────────

interface ReportSection {
  title_es: string;
  title_en: string;
  content_es: string;
  content_en: string;
}

interface OrgReportData {
  assignment_id: string;
  assignment_name: string;
  generated_at: string;
  cohort_meets_minimum: boolean;
  cohort_min_size: number;
  narrative: Record<string, ReportSection>;
  narrative_backend: string;
  report_prompt_version: string;
  privacy_note: string;        // ES (campo histórico)
  privacy_note_en?: string;    // EN (backend >= esta rama)
}

interface Props {
  assignmentId: string;
  adminKey: string;
}

type PanelState =
  | { phase: "idle" }
  | { phase: "loading" }
  | { phase: "ready"; data: OrgReportData }
  | { phase: "error"; message: string };

const SECTION_ORDER = [
  "section_1", "section_2", "section_3", "section_4", "section_5",
];

// ─── Componente ───────────────────────────────────────────────────────────────

export default function OrgReportPanel({ assignmentId, adminKey }: Props) {
  const { t } = useI18n();
  const [state, setState]   = useState<PanelState>({ phase: "idle" });
  const [lang, setLang]     = useState<"es" | "en">("es");
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">("idle");

  async function generate() {
    setState({ phase: "loading" });
    try {
      const res = await fetch(
        `/api/v1/assignments/${assignmentId}/org-report`,
        { headers: { Authorization: `Bearer ${adminKey}` } },
      );
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail ?? `HTTP ${res.status}`);
      }
      const data = (await res.json()) as OrgReportData;
      setState({ phase: "ready", data });
    } catch (err) {
      setState({ phase: "error", message: String((err as Error).message) });
    }
  }

  function sections(data: OrgReportData): ReportSection[] {
    return SECTION_ORDER
      .map((key) => data.narrative[key])
      .filter((s): s is ReportSection => Boolean(s));
  }

  /** Nota de privacidad en el idioma del informe (fallback: ES histórico). */
  function privacyNote(data: OrgReportData): string {
    return lang === "en" && data.privacy_note_en
      ? data.privacy_note_en
      : data.privacy_note;
  }

  function reportAsMarkdown(data: OrgReportData): string {
    const title =
      lang === "es"
        ? `# Informe organizacional — ${data.assignment_name}`
        : `# Organizational report — ${data.assignment_name}`;
    const meta =
      lang === "es"
        ? `> Generado: ${data.generated_at} · Narrado por: ${data.narrative_backend} · prompt v${data.report_prompt_version}\n>\n> ${privacyNote(data)}`
        : `> Generated: ${data.generated_at} · Narrated by: ${data.narrative_backend} · prompt v${data.report_prompt_version}\n>\n> ${privacyNote(data)}`;
    const body = sections(data)
      .map((s, i) =>
        lang === "es"
          ? `## §${i + 1} ${s.title_es}\n\n${s.content_es}`
          : `## §${i + 1} ${s.title_en}\n\n${s.content_en}`,
      )
      .join("\n\n");
    return `${title}\n\n${meta}\n\n${body}\n`;
  }

  async function copyReport(data: OrgReportData) {
    try {
      await navigator.clipboard.writeText(reportAsMarkdown(data));
      setCopyState("copied");
    } catch {
      // Clipboard no disponible (contexto no seguro / permiso denegado):
      // la descarga .md sigue funcionando como alternativa.
      setCopyState("failed");
    }
    setTimeout(() => setCopyState("idle"), 3000);
  }

  function downloadReport(data: OrgReportData) {
    const blob = new Blob([reportAsMarkdown(data)], {
      type: "text/markdown;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `informe-${data.assignment_name.replace(/\s+/g, "-").toLowerCase()}-${lang}.md`;
    a.click();
    URL.revokeObjectURL(url);
  }

  // ── Render ────────────────────────────────────────────────────────────────

  return (
    <div style={{ marginTop: "2rem" }}>
      <hr style={{ border: "none", borderTop: "1px solid #E5E7EB", margin: "1.5rem 0" }} />

      <div style={{
        display: "flex",
        alignItems: "baseline",
        justifyContent: "space-between",
        marginBottom: "0.75rem",
      }}>
        <div style={{
          fontSize: "0.68rem",
          fontFamily: "var(--f-mono)",
          color: "#6B7280",
          letterSpacing: "0.1em",
          textTransform: "uppercase",
        }}>
          {t("dashboard.orgReport.title")}
        </div>

        {state.phase === "ready" && (
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            <button
              className="janus-btn"
              onClick={() => setLang(lang === "es" ? "en" : "es")}
              style={btnSecondary}
              aria-label={lang === "es" ? "Switch report to English" : "Cambiar informe a español"}
            >
              {lang === "es" ? "EN" : "ES"}
            </button>
            <button className="janus-btn" onClick={() => copyReport(state.data)} style={btnSecondary}>
              {copyState === "copied" ? t("dashboard.orgReport.copied") : t("dashboard.orgReport.copy")}
            </button>
            <button className="janus-btn" onClick={() => downloadReport(state.data)} style={btnSecondary}>
              {t("dashboard.orgReport.download")}
            </button>
          </div>
        )}
      </div>

      {copyState === "failed" && (
        <div role="alert" style={{
          fontSize: "0.78rem",
          color: "#B91C1C",
          fontFamily: "var(--f-mono)",
          marginBottom: "0.75rem",
        }}>
          {t("dashboard.orgReport.copy_failed")}
        </div>
      )}

      {state.phase === "idle" && (
        <div>
          <p style={{
            fontSize: "0.85rem",
            color: "#6B7280",
            lineHeight: 1.6,
            marginBottom: "0.75rem",
          }}>
            {t("dashboard.orgReport.idle_description")}
          </p>
          <button className="janus-btn" onClick={generate} style={btnPrimary}>
            {t("dashboard.orgReport.generate")}
          </button>
        </div>
      )}

      {state.phase === "loading" && (
        <div role="status" style={{
          display: "flex",
          alignItems: "center",
          gap: "0.6rem",
          fontSize: "0.8rem",
          fontFamily: "var(--f-mono)",
          color: "#6B7280",
          padding: "1rem 0",
        }}>
          <div className="janus-spinner" aria-hidden="true" />
          {t("dashboard.orgReport.generating")}
        </div>
      )}

      {state.phase === "error" && (
        <div role="alert" style={{
          background: "#FEF2F2",
          border: "1px solid #FECACA",
          borderRadius: "6px",
          padding: "0.85rem 1rem",
          fontSize: "0.83rem",
          color: "#B91C1C",
          fontFamily: "var(--f-mono)",
        }}>
          {state.message}
          <button className="janus-btn" onClick={generate} style={{ ...btnSecondary, marginLeft: "0.75rem" }}>
            {t("dashboard.orgReport.retry")}
          </button>
        </div>
      )}

      {state.phase === "ready" && !state.data.cohort_meets_minimum && (
        <div style={{
          background: "#FFFBEB",
          border: "1px solid #FDE68A",
          borderRadius: "6px",
          padding: "1rem 1.25rem",
          fontSize: "0.88rem",
          color: "#92400E",
        }}>
          {t("dashboard.orgReport.cohort_guard", { min: String(state.data.cohort_min_size) })}
        </div>
      )}

      {state.phase === "ready" && state.data.cohort_meets_minimum && (
        <div>
          <div style={{
            background: "#FFFBEB",
            border: "1px solid #FDE68A",
            borderRadius: "6px",
            padding: "0.65rem 1rem",
            marginBottom: "1rem",
            fontSize: "0.78rem",
            color: "#92400E",
          }}>
            {t("dashboard.orgReport.draft_banner")}
          </div>

          {sections(state.data).map((s, idx) => (
            <div key={idx} style={{
              background: "#FFFFFF",
              border: "1px solid #E5E7EB",
              borderRadius: "6px",
              padding: "1.1rem 1.35rem",
              marginBottom: "0.75rem",
            }}>
              <div style={{
                fontSize: "0.72rem",
                fontFamily: "var(--f-mono)",
                color: "#6B7280",
                letterSpacing: "0.08em",
                textTransform: "uppercase",
                marginBottom: "0.5rem",
              }}>
                §{idx + 1} · {lang === "es" ? s.title_es : s.title_en}
              </div>
              <div style={{
                fontSize: "0.9rem",
                color: "#1F2937",
                lineHeight: 1.7,
                whiteSpace: "pre-wrap",
              }}>
                {lang === "es" ? s.content_es : s.content_en}
              </div>
            </div>
          ))}

          <div style={{
            fontSize: "0.68rem",
            color: "#9CA3AF",
            fontFamily: "var(--f-mono)",
            lineHeight: 1.8,
          }}>
            {privacyNote(state.data)}<br />
            {t("dashboard.orgReport.narrated_by")}: {state.data.narrative_backend} ·
            prompt v{state.data.report_prompt_version} ·
            {" "}{state.data.generated_at}
          </div>
        </div>
      )}
    </div>
  );
}

// ─── Estilos de botones ───────────────────────────────────────────────────────

const btnPrimary: React.CSSProperties = {
  background: "#111827",
  color: "#FFFFFF",
  border: "none",
  borderRadius: "6px",
  padding: "0.55rem 1.1rem",
  fontSize: "0.82rem",
  fontFamily: "var(--f-ui)",
  cursor: "pointer",
};

const btnSecondary: React.CSSProperties = {
  background: "#FFFFFF",
  color: "#374151",
  border: "1px solid #D1D5DB",
  borderRadius: "6px",
  padding: "0.35rem 0.8rem",
  fontSize: "0.75rem",
  fontFamily: "var(--f-ui)",
  cursor: "pointer",
};
