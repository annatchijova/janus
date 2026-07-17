/**
 * SimulationView — orquesta el flujo completo de una simulación.
 *
 * Ciclo de vida:
 *   1. Mount: GET /cases/{caseId}
 *   2. EMAIL_OPEN registrado al mostrar el caso
 *   3. Hover del body → HOVER_BODY (una sola vez)
 *   4. Clic CTX → BUTTON_CLICK[context] (no termina el caso)
 *   5. Clic acción → DECISION_SUBMIT → POST /sessions → onComplete(sessionId)
 *
 * Separación CTX / decisión final:
 *   Los botones de verificación (CTX_*) generan eventos BUTTON_CLICK con
 *   payload {button_category: "context"} → el event_normalizer los mapea a
 *   CONTEXT_RETRIEVAL (verification_depth). NO son decisiones terminales.
 *
 * Ruta: src/components/simulation/SimulationView.tsx
 */

import { useState, useEffect, useRef } from "react";
import { useI18n } from "../../i18n";
import { getCase, createSession } from "../../api/client";
import { ApiClientError } from "../../api/client";
import type { CaseResponse, RawEventIn, SessionCreateResponse } from "../../api/types";
import SimulationEmail from "./SimulationEmail";
import ButtonSet from "./ButtonSet";
import { LoadingScreen, ErrorScreen } from "../common/Status";

interface Props {
  caseId: string;
  userId: string;
  onComplete: (result: SessionCreateResponse) => void;
}

type SimState =
  | { phase: "loading" }
  | { phase: "ready";      caseData: CaseResponse; startedAt: number }
  | { phase: "submitting"; caseData: CaseResponse; startedAt: number }
  // Fallo cargando el caso: reintentar recarga desde cero (no hay telemetría aún).
  | { phase: "error";      message: string }
  // Fallo enviando la decisión: reintentar re-POSTea la MISMA sesión —
  // los eventos registrados (hovers, verificaciones, decisión) se conservan;
  // recargar el caso aquí destruiría la telemetría genuina del primer pase.
  | { phase: "submit_error"; caseData: CaseResponse; startedAt: number; message: string; decisionPath: string };

export default function SimulationView({ caseId, userId, onComplete }: Props) {
  const { locale, t } = useI18n();
  const [state, setState]           = useState<SimState>({ phase: "loading" });
  const [checkedCtx, setCheckedCtx] = useState<string[]>([]);
  const [attempt, setAttempt]       = useState(0);
  const events                      = useRef<RawEventIn[]>([]);

  useEffect(() => {
    setState({ phase: "loading" });
    let cancelled = false;
    events.current = [];
    setCheckedCtx([]);

    getCase(caseId)
      .then((caseData) => {
        if (cancelled) return;
        const startedAt = Date.now();
        events.current.push({ raw_type: "EMAIL_OPEN", offset_ms: 0 });
        setState({ phase: "ready", caseData, startedAt });
      })
      .catch((err) => {
        if (cancelled) return;
        const msg =
          err instanceof ApiClientError
            ? `${err.status}: ${err.detail}`
            : t("errors.load_case");
        setState({ phase: "error", message: msg });
      });

    return () => { cancelled = true; };
  }, [caseId, attempt]); // eslint-disable-line react-hooks/exhaustive-deps

  /* ── HOVER_BODY (implícito) ─────────────────────────────────────────────── */

  function handleHover(offsetMs: number) {
    events.current.push({ raw_type: "HOVER_BODY", offset_ms: offsetMs });
  }

  /* ── CTX — verificación previa, no terminal ─────────────────────────────── */

  function handleContextAction(code: string, offsetMs: number) {
    // Evitar duplicados (el botón ya queda deshabilitado en ButtonSet,
    // pero esta guarda es defensiva).
    if (checkedCtx.includes(code)) return;

    events.current.push({
      raw_type: "BUTTON_CLICK",
      offset_ms: offsetMs,
      payload: { button_category: "context", button_code: code },
    });

    setCheckedCtx((prev) => [...prev, code]);
  }

  /* ── Decisión final ─────────────────────────────────────────────────────── */

  async function handleDecision(code: string, offsetMs: number) {
    if (state.phase !== "ready") return;
    const { caseData, startedAt } = state;

    // Mapear el código del botón al path del decision_tree.
    const decisionPath =
      Object.entries(caseData.decision_tree).find(
        ([, branch]) => branch.trigger === code,
      )?.[0] ?? "NONE";

    events.current.push({
      raw_type: "DECISION_SUBMIT",
      offset_ms: offsetMs,
      payload: { button_code: code, decision_path: decisionPath },
    });

    await submitSession(caseData, startedAt, decisionPath);
  }

  /** POST de la sesión; reutilizado por el reintento sin regenerar eventos. */
  async function submitSession(
    caseData: CaseResponse,
    startedAt: number,
    decisionPath: string,
  ) {
    setState({ phase: "submitting", caseData, startedAt });

    try {
      const resp = await createSession({
        case_id:       caseId,
        user_id:       userId,
        decision_path: decisionPath,
        events:        events.current,
      });
      onComplete(resp);
    } catch (err) {
      const msg =
        err instanceof ApiClientError
          ? `${err.status}: ${err.detail}`
          : t("errors.submit");
      setState({ phase: "submit_error", caseData, startedAt, message: msg, decisionPath });
    }
  }

  /* ── Render ─────────────────────────────────────────────────────────────── */

  if (state.phase === "loading") {
    return <LoadingScreen background="var(--email-chrome)" />;
  }

  if (state.phase === "error") {
    return (
      <ErrorScreen
        message={state.message}
        onRetry={() => setAttempt((n) => n + 1)}
      />
    );
  }

  if (state.phase === "submit_error") {
    const { caseData, startedAt, decisionPath } = state;
    return (
      <ErrorScreen
        message={state.message}
        onRetry={() => submitSession(caseData, startedAt, decisionPath)}
      />
    );
  }

  const { caseData, startedAt } = state;
  const submitting = state.phase === "submitting";

  return (
    <div
      className="janus-fade"
      style={{
        minHeight: "100vh",
        background: "var(--email-chrome)",
        padding: "1.5rem 1rem 3rem",
        fontFamily: "var(--f-ui)",
      }}
    >
      <div style={{ maxWidth: "680px", margin: "0 auto" }}>
        <SimulationEmail
          simulation={caseData.simulation}
          locale={locale}
          startedAt={startedAt}
          onHover={handleHover}
        />

        <ButtonSet
          buttonSet={caseData.button_set}
          onDecision={handleDecision}
          onContextAction={handleContextAction}
          checkedContext={checkedCtx}
          startedAt={startedAt}
          disabled={submitting}
        />

        {submitting && (
          <div
            style={{
              marginTop: "1rem",
              fontSize: "0.75rem",
              color: "#9CA3AF",
              fontFamily: "var(--f-mono)",
            }}
          >
            {t("simulation.submit_decision")}
          </div>
        )}
      </div>
    </div>
  );
}
