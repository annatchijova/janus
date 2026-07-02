/**
 * WelcomeView — pantalla de bienvenida.
 *
 * Deliberadamente neutral: no menciona que es un test ni una simulación.
 * El texto es literal y directo, pensado para accesibilidad y neurodiversidad.
 *
 * Ruta: src/components/welcome/WelcomeView.tsx
 */

import { useI18n } from "../../i18n";

interface Props {
  onStart: () => void;
}

export default function WelcomeView({ onStart }: Props) {
  const { t } = useI18n();

  return (
    <div
      className="janus-fade"
      style={{
        minHeight: "100vh",
        background: "#FAFAFA",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: "2rem 1rem",
        fontFamily: "var(--f-ui)",
      }}
    >
      <div style={{ maxWidth: "440px", width: "100%" }}>
        {/* Eyebrow */}
        <div style={{
          fontSize: "0.68rem",
          letterSpacing: "0.16em",
          textTransform: "uppercase",
          color: "#9CA3AF",
          fontFamily: "var(--f-mono)",
          marginBottom: "2rem",
        }}>
          {t("welcome.eyebrow")}
        </div>

        {/* Título */}
        <h1 style={{
          fontSize: "1.75rem",
          fontWeight: 600,
          color: "#111827",
          lineHeight: 1.3,
          marginBottom: "1rem",
          fontFamily: "var(--f-ui)",
        }}>
          {t("welcome.title")}
        </h1>

        {/* Instrucciones — dos párrafos separados para facilitar lectura */}
        <p style={{
          fontSize: "1rem",
          color: "#6B7280",
          lineHeight: 1.7,
          marginBottom: "0.6rem",
        }}>
          {t("welcome.subtitle_1")}
        </p>
        <p style={{
          fontSize: "1rem",
          color: "#6B7280",
          lineHeight: 1.7,
          marginBottom: "2.5rem",
        }}>
          {t("welcome.subtitle_2")}
        </p>

        {/* Acción */}
        <button
          className="janus-start-btn"
          onClick={onStart}
        >
          {t("welcome.start")}
        </button>
      </div>
    </div>
  );
}
