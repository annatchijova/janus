/**
 * Status — estados compartidos de carga y error.
 *
 * LoadingScreen: spinner + texto visible (antes había un "…" sin contexto)
 * y role="status" para lectores de pantalla.
 *
 * ErrorScreen: mensaje + botón de reintento opcional. El mensaje técnico
 * se muestra en pequeño debajo de un texto humano.
 *
 * Ruta: src/components/common/Status.tsx
 */

import { useI18n } from "../../i18n";

export function LoadingScreen({
  label,
  background = "#FAFAFA",
}: {
  label?: string;
  background?: string;
}) {
  const { t } = useI18n();
  return (
    <div
      role="status"
      style={{
        minHeight: "100vh",
        background,
        display: "flex",
        flexDirection: "column",
        gap: "0.75rem",
        alignItems: "center",
        justifyContent: "center",
        fontFamily: "var(--f-mono)",
        fontSize: "0.8rem",
        color: "#6B7280",
      }}
    >
      <div className="janus-spinner" aria-hidden="true" />
      {label ?? t("common.loading")}
    </div>
  );
}

export function ErrorScreen({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void;
}) {
  const { t } = useI18n();
  return (
    <div
      role="alert"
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
      <div
        style={{
          maxWidth: "480px",
          width: "100%",
          border: "1px solid #FECACA",
          borderRadius: "6px",
          background: "#FEF2F2",
          padding: "1.5rem 1.75rem",
        }}
      >
        <p style={{ fontSize: "0.95rem", color: "#111827", fontWeight: 500, marginBottom: "0.5rem" }}>
          {t("common.error_title")}
        </p>
        <p
          style={{
            fontSize: "0.8rem",
            color: "#B91C1C",
            fontFamily: "var(--f-mono)",
            lineHeight: 1.6,
            marginBottom: onRetry ? "1.25rem" : 0,
            wordBreak: "break-word",
          }}
        >
          {message}
        </p>
        {onRetry && (
          <button className="janus-start-btn" onClick={onRetry} style={{ padding: "0.6rem 1.5rem", fontSize: "0.85rem" }}>
            {t("common.retry")}
          </button>
        )}
      </div>
    </div>
  );
}
