/**
 * ReportView — documento forense para el participante.
 *
 * Lo que ve el usuario:
 *   - Perfil conductual (badge con color semántico)
 *   - Cinco secciones narrativas generadas por el LLM (Gemini)
 *   - Footer con ID de sesión y versión del motor
 *
 * Lo que NO ve el usuario:
 *   - Scores DIUCP (van al dashboard de HR como métricas agregadas)
 *   - El veredicto binario ("acertaste / fallaste")
 *
 * Tipografía del reporte:
 *   - Header: fondo navy institucional (#1B3A6B)
 *   - Títulos de sección: DM Serif Display (autoridad forense)
 *   - Body: Inter (legibilidad)
 *   - Metadatos: IBM Plex Mono (precisión técnica)
 *
 * Ruta: src/components/report/ReportView.tsx
 */

import { useState, useEffect } from "react";
import { useI18n } from "../../i18n";
import { getReport } from "../../api/client";
import { ApiClientError } from "../../api/client";
import type { ReportResponse, ReportSection } from "../../api/types";

interface Props {
  sessionId: string;
  caseId: string;
}

type ReportState =
  | { phase: "loading" }
  | { phase: "ready";  data: ReportResponse }
  | { phase: "error";  message: string };

/* ── Estilos de perfil conductual ─────────────────────────────────────────── */

const PROFILE_STYLE: Record<string, { bg: string; text: string; border: string }> = {
  VERIFICA:            { bg: "#F0FDF4", text: "#166534", border: "#86EFAC" },
  CORRECTO_SILENCIOSO: { bg: "#EFF6FF", text: "#1D4ED8", border: "#BFDBFE" },
  COMPROMETIDO:        { bg: "#FEF2F2", text: "#991B1B", border: "#FECACA" },
  SOBRE_REACCION:      { bg: "#FFFBEB", text: "#92400E", border: "#FDE68A" },
};

const DEFAULT_PROFILE_STYLE = { bg: "#F3F4F6", text: "#374151", border: "#D1D5DB" };

/* ── ProfileBadge ─────────────────────────────────────────────────────────── */

function ProfileBadge({ profile }: { profile: string }) {
  const s = PROFILE_STYLE[profile] ?? DEFAULT_PROFILE_STYLE;

  // Etiqueta legible del perfil — fallback al código si no está mapeado.
  const LABELS: Record<string, { es: string; en: string }> = {
    VERIFICA:            { es: "Verificador",        en: "Verifier"        },
    CORRECTO_SILENCIOSO: { es: "Correcto silencioso", en: "Correct — silent" },
    COMPROMETIDO:        { es: "Comprometido",        en: "Compromised"     },
    SOBRE_REACCION:      { es: "Sobre-reacción",      en: "Over-reaction"   },
  };

  const { locale } = useI18n();
  const label = LABELS[profile]?.[locale] ?? profile;

  return (
    <span
      style={{
        display: "inline-block",
        background: s.bg,
        color: s.text,
        border: `1px solid ${s.border}`,
        borderRadius: "3px",
        padding: "0.3rem 0.8rem",
        fontSize: "0.78rem",
        fontWeight: 600,
        fontFamily: "var(--f-mono)",
        letterSpacing: "0.04em",
      }}
    >
      {label}
    </span>
  );
}

/* ── Sección narrativa ────────────────────────────────────────────────────── */

function Section({
  section,
  locale,
  index,
}: {
  section: ReportSection;
  locale: "es" | "en";
  index: number;
}) {
  const title   = locale === "es" ? section.title_es   : section.title_en;
  const content = locale === "es" ? section.content_es : section.content_en;

  return (
    <div
      style={{
        paddingBottom: "2rem",
        marginBottom: "2rem",
        borderBottom: "1px solid var(--rpt-border)",
      }}
    >
      {/* Número de sección */}
      <div
        style={{
          fontSize: "0.65rem",
          fontFamily: "var(--f-mono)",
          color: "#9CA3AF",
          letterSpacing: "0.12em",
          textTransform: "uppercase",
          marginBottom: "0.4rem",
        }}
      >
        0{index + 1}
      </div>

      {/* Título en serif */}
      <h3
        style={{
          fontFamily: "var(--f-doc)",
          fontSize: "1.3rem",
          fontWeight: 400,
          color: "var(--rpt-navy)",
          marginBottom: "0.75rem",
          lineHeight: 1.25,
        }}
      >
        {title}
      </h3>

      {/* Contenido narrativo */}
      <p
        style={{
          fontFamily: "var(--f-ui)",
          fontSize: "0.95rem",
          color: "var(--rpt-text)",
          lineHeight: 1.8,
          whiteSpace: "pre-wrap",
        }}
      >
        {content}
      </p>
    </div>
  );
}

/* ── ReportView ───────────────────────────────────────────────────────────── */

export default function ReportView({ sessionId, caseId }: Props) {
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
            : t("errors.load_report");
        setState({ phase: "error", message: msg });
      });

    return () => { cancelled = true; };
  }, [sessionId]); // eslint-disable-line react-hooks/exhaustive-deps

  /* ── Loading ─────────────────────────────────────────────────────────── */

  if (state.phase === "loading") {
    return (
      <div
        style={{
          minHeight: "100vh",
          background: "var(--rpt-bg)",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          fontFamily: "var(--f-mono)",
          fontSize: "0.8rem",
          color: "#9CA3AF",
        }}
      >
        {t("report.loading")}
      </div>
    );
  }

  /* ── Error ───────────────────────────────────────────────────────────── */

  if (state.phase === "error") {
    return (
      <div
        style={{
          padding: "2rem",
          color: "#B91C1C",
          fontFamily: "var(--f-mono)",
          fontSize: "0.85rem",
          border: "1px solid #FECACA",
          borderRadius: "4px",
          margin: "2rem",
          background: "#FEF2F2",
        }}
      >
        {state.message}
      </div>
    );
  }

  /* ── Reporte ─────────────────────────────────────────────────────────── */

  const { data } = state;
  const profile  = data.behavioral_profile;
  const sections = Object.keys(data.report)
    .sort()
    .map((k) => data.report[k]);

  return (
    <div
      className="janus-fade"
      style={{
        minHeight: "100vh",
        background: "var(--rpt-bg)",
        fontFamily: "var(--f-ui)",
      }}
    >
      {/* ── Header navy ─────────────────────────────────────────────────── */}
      <div
        style={{
          background: "var(--rpt-navy)",
          padding: "2.5rem 1.5rem 2rem",
        }}
      >
        <div style={{ maxWidth: "680px", margin: "0 auto" }}>
          {/* Eyebrow */}
          <div
            style={{
              fontSize: "0.65rem",
              fontFamily: "var(--f-mono)",
              color: "rgba(255,255,255,0.45)",
              letterSpacing: "0.16em",
              textTransform: "uppercase",
              marginBottom: "0.75rem",
            }}
          >
            {t("report.eyebrow")} · {caseId}
          </div>

          {/* Título */}
          <h1
            style={{
              fontFamily: "var(--f-doc)",
              fontSize: "2rem",
              fontWeight: 400,
              color: "#FFFFFF",
              lineHeight: 1.2,
              marginBottom: "1.25rem",
            }}
          >
            {t("report.heading")}
          </h1>

          {/* Badge de perfil */}
          <ProfileBadge profile={profile} />
        </div>
      </div>

      {/* ── Cuerpo del reporte ───────────────────────────────────────────── */}
      <div
        style={{
          maxWidth: "680px",
          margin: "0 auto",
          padding: "3rem 1.5rem 5rem",
        }}
      >
        {sections.map((section, i) => (
          <Section
            key={i}
            section={section}
            locale={locale}
            index={i}
          />
        ))}

        {/* ── Footer ─────────────────────────────────────────────────── */}
        <div
          style={{
            fontSize: "0.7rem",
            color: "#9CA3AF",
            fontFamily: "var(--f-mono)",
            borderTop: "1px solid var(--rpt-border)",
            paddingTop: "1.5rem",
            marginTop: "0.5rem",
            lineHeight: 1.9,
          }}
        >
          {caseId} · {sessionId}<br />
          {data.system_notes.engine_version}<br />
          {t("report.footer")}
          {data.system_notes.silent_system_failure && (
            <span style={{ color: "#B91C1C", marginLeft: "0.5rem" }}>
              ⚠ silent system failure
            </span>
          )}
        </div>
      </div>
    </div>
  );
}
