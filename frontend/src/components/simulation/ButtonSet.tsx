/**
 * ButtonSet — panel de decisión en dos secciones.
 *
 * SECCIÓN 1 — Verificación previa (botones CTX):
 *   Clic → llama onContextAction(code, offsetMs). NO submite la sesión.
 *   El backend recibe un evento BUTTON_CLICK con button_category: "context".
 *   El botón queda marcado como verificado (checkmark) y, si el caso define
 *   `reveals`, se muestra la información obtenida al verificar — la
 *   recompensa por verificar es la respuesta, no un simple checkmark.
 *
 * SECCIÓN 2 — Acción final (botones primary + decoy):
 *   Todos visualmente iguales — no se telegrafía cuál es "correcto".
 *   Clic → llama onDecision(code, offsetMs). Submite y termina el caso.
 *
 * Ruta: src/components/simulation/ButtonSet.tsx
 */

import type { ButtonDef, ContextButtonDef } from "../../api/types";
import { useI18n } from "../../i18n";

interface ButtonGroup {
  primary: ButtonDef[];
  context: ContextButtonDef[];
  decoy: ButtonDef[];
}

interface Props {
  buttonSet: ButtonGroup;
  onDecision: (code: string, offsetMs: number) => void;
  onContextAction: (code: string, offsetMs: number) => void;
  checkedContext: string[];   // códigos CTX ya verificados
  startedAt: number;
  disabled: boolean;
}

/* ── Label de sección ─────────────────────────────────────────────────────── */

function SectionLabel({ children }: { children: React.ReactNode }) {
  return (
    <div
      style={{
        fontSize: "0.68rem",
        fontWeight: 500,
        letterSpacing: "0.1em",
        textTransform: "uppercase",
        color: "#9CA3AF",
        fontFamily: "var(--f-mono)",
        marginBottom: "0.5rem",
      }}
    >
      {children}
    </div>
  );
}

/* ── ButtonSet ────────────────────────────────────────────────────────────── */

export default function ButtonSet({
  buttonSet,
  onDecision,
  onContextAction,
  checkedContext,
  startedAt,
  disabled,
}: Props) {
  const { locale, t } = useI18n();

  // Botones de acción = primary + decoy mezclados en un solo listado.
  // El orden original del JSON se respeta (primary primero, luego decoy).
  const actionButtons = [...buttonSet.primary, ...buttonSet.decoy];

  return (
    <div style={{ fontFamily: "var(--f-ui)" }}>

      {/* ── Verificación previa (CTX) ──────────────────────────────────── */}
      {buttonSet.context.length > 0 && (
        <div style={{ marginBottom: "1.25rem" }}>
          <SectionLabel>{t("simulation.ctx_label")}</SectionLabel>
          <div style={{ display: "flex", flexDirection: "column", gap: "0.3rem" }}>
            {buttonSet.context.map((btn) => {
              const checked = checkedContext.includes(btn.code);
              const revealed = checked && btn.reveals ? btn.reveals[locale] : null;
              const revealId = `janus-reveal-${btn.code}`;
              return (
                <div key={btn.code}>
                  {/* aria-disabled en vez de disabled al quedar verificado:
                      un disabled real expulsa el foco del teclado y hace el
                      botón (y su nota revelada) inalcanzable para lectores
                      de pantalla. Los handlers ya ignoran clics repetidos. */}
                  <button
                    disabled={disabled}
                    aria-disabled={checked || disabled}
                    className={`janus-ctx-btn${checked ? " checked" : ""}`}
                    aria-pressed={checked}
                    aria-describedby={revealed ? revealId : undefined}
                    style={revealed ? { borderRadius: "4px 4px 0 0" } : undefined}
                    onClick={() =>
                      onContextAction(btn.code, Date.now() - startedAt)
                    }
                  >
                    <span
                      aria-hidden="true"
                      style={{
                        fontFamily: "var(--f-mono)",
                        fontSize: "0.75rem",
                        width: "14px",
                        flexShrink: 0,
                        lineHeight: 1,
                      }}
                    >
                      {checked ? "✓" : "○"}
                    </span>
                    {btn.label[locale]}
                  </button>
                  {revealed && (
                    <div id={revealId} className="janus-reveal janus-fade">
                      {revealed}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* ── Acción final ───────────────────────────────────────────────── */}
      {actionButtons.length > 0 && (
        <div>
          <SectionLabel>{t("simulation.action_label")}</SectionLabel>
          <div style={{ display: "flex", flexDirection: "column", gap: "0.3rem" }}>
            {actionButtons.map((btn) => (
              <button
                key={btn.code}
                disabled={disabled}
                className="janus-act-btn"
                onClick={() =>
                  onDecision(btn.code, Date.now() - startedAt)
                }
              >
                {btn.label[locale]}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
