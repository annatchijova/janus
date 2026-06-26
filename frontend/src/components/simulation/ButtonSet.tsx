/**
 * ButtonSet — renders primary, context, and decoy buttons.
 *
 * The decision_path submitted to the backend is the button's `code` field.
 * onDecision fires once (disabled after first click).
 */

import type { CSSProperties } from "react";
import type { ButtonDef } from "../../api/types";
import { useI18n } from "../../i18n";

interface ButtonGroup {
  primary: ButtonDef[];
  context: ButtonDef[];
  decoy: ButtonDef[];
}

interface Props {
  buttonSet: ButtonGroup;
  onDecision: (code: string, offsetMs: number) => void;
  startedAt: number;
  disabled: boolean;
}

const GROUP_STYLE: Record<string, CSSProperties> = {
  primary: { backgroundColor: "#1a56db", color: "#fff" },
  context: { backgroundColor: "#fff", color: "#1a56db", border: "1px solid #1a56db" },
  decoy:   { backgroundColor: "#f3f4f6", color: "#6b7280" },
};

function ButtonRow({
  buttons,
  kind,
  onDecision,
  startedAt,
  disabled,
  locale,
}: {
  buttons: ButtonDef[];
  kind: "primary" | "context" | "decoy";
  onDecision: (code: string, offsetMs: number) => void;
  startedAt: number;
  disabled: boolean;
  locale: "es" | "en";
}) {
  if (buttons.length === 0) return null;

  return (
    <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.5rem" }}>
      {buttons.map((btn) => (
        <button
          key={btn.code}
          disabled={disabled}
          onClick={() => onDecision(btn.code, Date.now() - startedAt)}
          style={{
            padding: "0.5rem 1rem",
            borderRadius: "4px",
            border: "none",
            cursor: disabled ? "not-allowed" : "pointer",
            fontSize: "0.9rem",
            opacity: disabled ? 0.6 : 1,
            ...GROUP_STYLE[kind],
          }}
        >
          {btn.label[locale]}
        </button>
      ))}
    </div>
  );
}

export default function ButtonSet({ buttonSet, onDecision, startedAt, disabled }: Props) {
  const { locale } = useI18n();

  return (
    <div>
      <ButtonRow buttons={buttonSet.primary} kind="primary" onDecision={onDecision} startedAt={startedAt} disabled={disabled} locale={locale} />
      <ButtonRow buttons={buttonSet.context} kind="context" onDecision={onDecision} startedAt={startedAt} disabled={disabled} locale={locale} />
      <ButtonRow buttons={buttonSet.decoy}   kind="decoy"   onDecision={onDecision} startedAt={startedAt} disabled={disabled} locale={locale} />
    </div>
  );
}
