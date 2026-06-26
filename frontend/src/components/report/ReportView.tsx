/**
 * ReportView — displays the 5 bilingual report sections after a session.
 *
 * Loads GET /sessions/{sessionId}/report.
 * Sections are keyed "section_1" … "section_5" and rendered in order.
 * Each section has title_{locale} and content_{locale}.
 */

import { useState, useEffect } from "react";
import { useI18n } from "../../i18n";
import { getReport } from "../../api/client";
import { ApiClientError } from "../../api/client";
import type { ReportResponse, ReportSection } from "../../api/types";

interface Props {
  sessionId: string;
}

type ReportState =
  | { phase: "loading" }
  | { phase: "ready"; data: ReportResponse }
  | { phase: "error"; message: string };

const RISK_TIER_COLOR: Record<string, string> = {
  RESILIENT: "#15803d",
  OBSERVANT: "#1d4ed8",
  UNCERTAIN: "#b45309",
  REQUIRES_TRAINING: "#b91c1c",
};

function DiucpBadge({ data }: { data: ReportResponse }) {
  const { locale } = useI18n();
  const { diucp_summary: d, system_notes: n } = data;
  const tierColor = RISK_TIER_COLOR[d.risk_tier] ?? "#555";

  return (
    <div
      style={{
        border: "1px solid #e5e7eb",
        borderRadius: "6px",
        padding: "1rem 1.25rem",
        marginBottom: "1.5rem",
        display: "grid",
        gridTemplateColumns: "repeat(3, 1fr)",
        gap: "0.75rem",
        fontSize: "0.9rem",
      }}
    >
      <Metric label={locale === "es" ? "DIUCP" : "DIUCP"} value={d.diucp} />
      <Metric label={locale === "es" ? "Profundidad" : "Depth"} value={String(d.verification_depth)} />
      <Metric label={locale === "es" ? "Seguridad" : "Safety"} value={String(d.action_safety)} />
      <Metric label={locale === "es" ? "Contexto" : "Context"} value={d.context_sensitivity} />
      <div style={{ gridColumn: "1 / -1" }}>
        <span style={{ fontWeight: 600, color: tierColor }}>{d.risk_tier}</span>
        {n.silent_system_failure && (
          <span style={{ marginLeft: "0.75rem", color: "#b91c1c", fontSize: "0.8rem" }}>
            ⚠ silent system failure
          </span>
        )}
      </div>
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div style={{ fontSize: "0.75rem", color: "#6b7280", textTransform: "uppercase" }}>{label}</div>
      <div style={{ fontWeight: 600 }}>{value}</div>
    </div>
  );
}

function Section({ section, locale }: { section: ReportSection; locale: "es" | "en" }) {
  const title   = locale === "es" ? section.title_es   : section.title_en;
  const content = locale === "es" ? section.content_es : section.content_en;

  return (
    <div style={{ marginBottom: "1.5rem" }}>
      <h2 style={{ fontSize: "1rem", fontWeight: 600, marginBottom: "0.5rem" }}>{title}</h2>
      <div style={{ whiteSpace: "pre-wrap", lineHeight: 1.7, color: "#374151" }}>{content}</div>
    </div>
  );
}

export default function ReportView({ sessionId }: Props) {
  const { locale, t } = useI18n();
  const [state, setState] = useState<ReportState>({ phase: "loading" });

  useEffect(() => {
    let cancelled = false;

    getReport(sessionId)
      .then((data) => {
        if (!cancelled) setState({ phase: "ready", data });
      })
      .catch((err) => {
        if (cancelled) return;
        const msg =
          err instanceof ApiClientError
            ? `${err.status}: ${err.detail}`
            : String(err);
        setState({ phase: "error", message: msg });
      });

    return () => { cancelled = true; };
  }, [sessionId]);

  if (state.phase === "loading") {
    return <p style={{ color: "#888" }}>{t("report.title")}…</p>;
  }

  if (state.phase === "error") {
    return (
      <div style={{ color: "#b91c1c", padding: "1rem", border: "1px solid #fca5a5", borderRadius: "4px" }}>
        <strong>Error:</strong> {state.message}
      </div>
    );
  }

  const { data } = state;
  const sectionKeys = Object.keys(data.report).sort();

  return (
    <div>
      <DiucpBadge data={data} />
      <hr style={{ border: "none", borderTop: "1px solid #e5e7eb", margin: "1rem 0 1.5rem" }} />
      {sectionKeys.map((key) => (
        <Section key={key} section={data.report[key]} locale={locale} />
      ))}
      <div style={{ fontSize: "0.75rem", color: "#9ca3af", marginTop: "2rem" }}>
        session: {sessionId} · engine: {data.system_notes.engine_version}
      </div>
    </div>
  );
}
