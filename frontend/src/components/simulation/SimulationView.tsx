/**
 * SimulationView — orchestrates the full simulation flow.
 *
 * Lifecycle:
 *   1. Mount: load case via GET /cases/{caseId}
 *   2. Show email + buttons; record EMAIL_OPEN event
 *   3. User hovers email body → HOVER_BODY event
 *   4. User clicks a button → DECISION_SUBMIT event; POST /sessions
 *   5. onComplete(sessionId) fires
 *
 * All event offsets are relative to startedAt (Date.now() at EMAIL_OPEN).
 */

import { useState, useEffect, useRef } from "react";
import { useI18n } from "../../i18n";
import { getCase, createSession } from "../../api/client";
import { ApiClientError } from "../../api/client";
import type { CaseResponse, RawEventIn } from "../../api/types";
import SimulationEmail from "./SimulationEmail";
import ButtonSet from "./ButtonSet";

interface Props {
  caseId: string;
  userId: string;
  onComplete: (sessionId: string) => void;
}

type SimState =
  | { phase: "loading" }
  | { phase: "ready"; caseData: CaseResponse; startedAt: number }
  | { phase: "submitting"; caseData: CaseResponse; startedAt: number }
  | { phase: "error"; message: string };

export default function SimulationView({ caseId, userId, onComplete }: Props) {
  const { locale, t } = useI18n();
  const [state, setState] = useState<SimState>({ phase: "loading" });
  const events = useRef<RawEventIn[]>([]);

  useEffect(() => {
    let cancelled = false;
    events.current = [];

    getCase(caseId)
      .then((caseData) => {
        if (cancelled) return;
        const startedAt = Date.now();
        // Record EMAIL_OPEN immediately when case is displayed.
        events.current.push({ raw_type: "EMAIL_OPEN", offset_ms: 0 });
        setState({ phase: "ready", caseData, startedAt });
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
  }, [caseId]);

  function handleHover(offsetMs: number) {
    events.current.push({ raw_type: "HOVER_BODY", offset_ms: offsetMs });
  }

  async function handleDecision(code: string, offsetMs: number) {
    if (state.phase !== "ready") return;
    const { caseData, startedAt } = state;

    // Map button code → decision path letter via decision_tree triggers.
    const decisionPath =
      Object.entries(caseData.decision_tree).find(
        ([, branch]) => branch.trigger === code,
      )?.[0] ?? "NONE";

    events.current.push({
      raw_type: "DECISION_SUBMIT",
      offset_ms: offsetMs,
      payload: { button_code: code, decision_path: decisionPath },
    });

    setState({ phase: "submitting", caseData, startedAt });

    try {
      const resp = await createSession({
        case_id: caseId,
        user_id: userId,
        decision_path: decisionPath,
        events: events.current,
      });
      onComplete(resp.session_id);
    } catch (err) {
      const msg =
        err instanceof ApiClientError
          ? `${err.status}: ${err.detail}`
          : String(err);
      setState({ phase: "error", message: msg });
    }
  }

  if (state.phase === "loading") {
    return <p style={{ color: "#888" }}>Cargando caso…</p>;
  }

  if (state.phase === "error") {
    return (
      <div style={{ color: "#b91c1c", padding: "1rem", border: "1px solid #fca5a5", borderRadius: "4px" }}>
        <strong>Error:</strong> {state.message}
      </div>
    );
  }

  const { caseData, startedAt } = state;
  const submitting = state.phase === "submitting";

  return (
    <div>
      <p style={{ color: "#555", marginBottom: "1rem" }}>
        {t("simulation.review_email")}
      </p>

      <SimulationEmail
        simulation={caseData.simulation}
        locale={locale}
        startedAt={startedAt}
        onHover={handleHover}
      />

      <ButtonSet
        buttonSet={caseData.button_set}
        onDecision={handleDecision}
        startedAt={startedAt}
        disabled={submitting}
      />

      {submitting && (
        <p style={{ color: "#888", marginTop: "0.75rem", fontSize: "0.9rem" }}>
          {t("simulation.submit_decision")}…
        </p>
      )}
    </div>
  );
}
