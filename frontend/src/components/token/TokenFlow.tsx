/**
 * TokenFlow — flujo completo del participante vía token.
 *
 * Entrada: ?token=<uuid>
 *
 * Fases:
 *   redeeming  → POST /api/v1/sim/auth (canjear token → cookie)
 *   simulating → GET /sim/next → GET /surface/{case_id} → POST /sim/sessions
 *   reporting  → GET /sim/sessions/{last_session_id}/report
 *   done       → pantalla de cierre
 *
 * NO muestra progreso ("caso 2 de 5"). El participante solo ve el email actual.
 * NO expone el admin key. Usa la cookie HttpOnly del backend.
 *
 * Ruta: src/components/token/TokenFlow.tsx
 */

import { useState, useEffect, useRef } from "react";
import { useI18n } from "../../i18n";
import SimulationEmail from "../simulation/SimulationEmail";
import ButtonSet from "../simulation/ButtonSet";
import ReportView from "../report/ReportView";
import { LoadingScreen, ErrorScreen } from "../common/Status";
import type { CaseSimulation, RawEventIn } from "../../api/types";

interface Props {
  token: string;
}

// ─── Tipos de respuesta del backend ──────────────────────────────────────────

interface SimAuthResponse {
  status: string;
  cases_total: number;
  cases_completed: number;
}

interface SimNextResponse {
  next_case_id: string | null;
  case_index: number;
  cases_total: number;
  cases_completed: number;
  is_complete: boolean;
}

interface SurfaceEmail {
  subject: { es: string; en: string };
  body: { es: string; en: string };
  from_display: string;
  from_address: { es: string; en: string };
  role: { es: string; en: string };
}

interface SurfaceButton {
  code: string;
  label: { es: string; en: string };
}

interface SurfaceContextButton extends SurfaceButton {
  reveals: { es: string; en: string } | null;
}

interface SurfaceResponse {
  case_id: string;
  channel: string;
  email: SurfaceEmail;
  buttons: {
    primary: SurfaceButton[];
    context: SurfaceContextButton[];
    decoy: SurfaceButton[];
  };
  case_index: number;
  cases_total: number;
}

interface SimSessionResponse {
  session_id: string;
  behavioral_profile: string;
}

// ─── Estado de la fase de simulación ─────────────────────────────────────────

type TokenPhase =
  | { kind: "redeeming" }
  | { kind: "loading_case" }
  | { kind: "simulating"; surface: SurfaceResponse; startedAt: number }
  | { kind: "submitting"; surface: SurfaceResponse; startedAt: number }
  | { kind: "reporting"; sessionId: string; caseId: string }
  | { kind: "done" }
  // Fallo en canje/carga: el reintento recarga la página (el canje es idempotente).
  | { kind: "error"; message: string }
  // Fallo enviando la decisión: el reintento re-POSTea la MISMA sesión —
  // recargar aquí descartaría los eventos registrados y forzaría a rehacer
  // el caso con conocimiento previo (telemetría corrupta).
  | { kind: "submit_error"; surface: SurfaceResponse; startedAt: number; message: string; code: string };

// ─── Función fetch con cookie (credentials: include) ─────────────────────────

async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const res = await fetch(`/api/v1${path}`, {
    ...options,
    credentials: "include",   // enviar cookie HttpOnly en cada request
    headers: {
      "Content-Type": "application/json",
      ...(options.headers ?? {}),
    },
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({})) as { detail?: string };
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

// ─── TokenFlow ────────────────────────────────────────────────────────────────

export default function TokenFlow({ token }: Props) {
  const { locale, t } = useI18n();
  const [phase, setPhase] = useState<TokenPhase>({ kind: "redeeming" });
  const events = useRef<RawEventIn[]>([]);
  const [checkedCtx, setCheckedCtx] = useState<string[]>([]);
  const lastSessionId = useRef<string | null>(null);

  // ── 1. Canjear token ────────────────────────────────────────────────────────
  useEffect(() => {
    let cancelled = false;

    apiFetch<SimAuthResponse>("/sim/auth", {
      method: "POST",
      body: JSON.stringify({ token }),
    })
      .then(() => {
        if (!cancelled) loadNextCase();
      })
      .catch((err) => {
        if (!cancelled) setPhase({ kind: "error", message: String(err.message) });
      });

    return () => { cancelled = true; };
  }, [token]); // eslint-disable-line react-hooks/exhaustive-deps

  // ── 2. Cargar próximo caso ──────────────────────────────────────────────────
  async function loadNextCase() {
    setPhase({ kind: "loading_case" });
    events.current = [];
    setCheckedCtx([]);

    try {
      const next = await apiFetch<SimNextResponse>("/sim/next");

      if (next.is_complete || next.next_case_id === null) {
        // Todos los casos completados
        if (lastSessionId.current) {
          setPhase({
            kind: "reporting",
            sessionId: lastSessionId.current,
            caseId: "",  // el ReportView no necesita el caseId para el endpoint sim
          });
        } else {
          setPhase({ kind: "done" });
        }
        return;
      }

      const surface = await apiFetch<SurfaceResponse>(
        `/surface/${encodeURIComponent(next.next_case_id)}`
      );

      events.current.push({ raw_type: "EMAIL_OPEN", offset_ms: 0 });

      setPhase({
        kind: "simulating",
        surface,
        startedAt: Date.now(),
      });
    } catch (err) {
      setPhase({ kind: "error", message: String((err as Error).message) });
    }
  }

  // ── 3. Hover del body ───────────────────────────────────────────────────────
  function handleHover(offsetMs: number) {
    events.current.push({ raw_type: "HOVER_BODY", offset_ms: offsetMs });
  }

  // ── 4. Verificación CTX (no submite) ────────────────────────────────────────
  function handleContextAction(code: string, offsetMs: number) {
    if (checkedCtx.includes(code)) return;
    events.current.push({
      raw_type: "BUTTON_CLICK",
      offset_ms: offsetMs,
      payload: { button_category: "context", button_code: code },
    });
    setCheckedCtx((prev) => [...prev, code]);
  }

  // ── 5. Decisión final ────────────────────────────────────────────────────────
  async function handleDecision(code: string, offsetMs: number) {
    if (phase.kind !== "simulating") return;
    const { surface, startedAt } = phase;

    // Mapear código → path del decision_tree (sim_sessions acepta cualquier path válido)
    events.current.push({
      raw_type: "DECISION_SUBMIT",
      offset_ms: offsetMs,
      payload: { button_code: code },
    });

    await submitSession(surface, startedAt, code);
  }

  /** POST de la sesión; reutilizado por el reintento sin regenerar eventos. */
  async function submitSession(surface: SurfaceResponse, startedAt: number, code: string) {
    setPhase({ kind: "submitting", surface, startedAt });

    try {
      const resp = await apiFetch<SimSessionResponse>("/sim/sessions", {
        method: "POST",
        body: JSON.stringify({
          case_id: surface.case_id,
          decision_path: code,   // el backend mapea el código al path
          events: events.current,
        }),
      });

      lastSessionId.current = resp.session_id;

      // Cargar siguiente caso
      await loadNextCase();
    } catch (err) {
      setPhase({ kind: "submit_error", surface, startedAt, message: String((err as Error).message), code });
    }
  }

  // ── Render ──────────────────────────────────────────────────────────────────

  if (phase.kind === "redeeming" || phase.kind === "loading_case") {
    return <LoadingScreen background="var(--email-chrome)" />;
  }

  if (phase.kind === "error") {
    return (
      <ErrorScreen
        message={phase.message}
        // Solo para fallos de canje/carga: el canje es idempotente y recargar
        // retoma el flujo en el próximo caso pendiente. (Los fallos de envío
        // usan submit_error, que reintenta el POST sin recargar.)
        onRetry={() => window.location.reload()}
      />
    );
  }

  if (phase.kind === "submit_error") {
    const { surface, startedAt, code } = phase;
    return (
      <ErrorScreen
        message={phase.message}
        onRetry={() => submitSession(surface, startedAt, code)}
      />
    );
  }

  if (phase.kind === "reporting" && phase.sessionId) {
    // Carga desde el endpoint de participante (cookie) y renderiza el
    // ReportView de presentación pura con los datos ya cargados.
    return (
      <ParticipantReportView
        sessionId={phase.sessionId}
        locale={locale}
      />
    );
  }

  if (phase.kind === "done") {
    return (
      <div style={{
        minHeight: "100vh",
        background: "#FAFAFA",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        fontFamily: "var(--f-ui)",
      }}>
        <div style={{ maxWidth: "440px", textAlign: "center", padding: "2rem" }}>
          <div style={{
            fontSize: "0.68rem",
            fontFamily: "var(--f-mono)",
            color: "#9CA3AF",
            letterSpacing: "0.12em",
            textTransform: "uppercase",
            marginBottom: "1.5rem",
          }}>
            Janus · Completado
          </div>
          <h1 style={{
            fontSize: "1.5rem",
            fontWeight: 600,
            color: "#111827",
            marginBottom: "0.75rem",
          }}>
            {locale === "es"
              ? "Sesión completada"
              : "Session complete"}
          </h1>
          <p style={{
            fontSize: "0.95rem",
            color: "#6B7280",
            lineHeight: 1.7,
          }}>
            {locale === "es"
              ? "Tu participación fue registrada. El análisis estará disponible a través del administrador de tu organización."
              : "Your participation has been recorded. The analysis will be available through your organization's administrator."}
          </p>
        </div>
      </div>
    );
  }

  // Simulación activa (simulating | submitting)
  if (phase.kind !== "simulating" && phase.kind !== "submitting") return null;

  const { surface, startedAt } = phase;
  const submitting = phase.kind === "submitting";

  // Adaptar SurfaceResponse al formato que espera SimulationEmail (CaseSimulation)
  const simulationForEmail: CaseSimulation = {
    channel: surface.channel,
    timing_context: {},
    sender: {
      display_name: surface.email.from_display,
      role: surface.email.role,
      is_fabricated: false,
    },
    email: {
      subject: surface.email.subject,
      body: surface.email.body,
      from_display: surface.email.from_display,
      from_address: surface.email.from_address,
    },
  };

  // Adaptar botones al formato de ButtonSet — `reveals` se conserva:
  // es la recompensa por verificar (se muestra al hacer clic en el CTX).
  const buttonSet = {
    primary: surface.buttons.primary,
    context: surface.buttons.context,
    decoy: surface.buttons.decoy,
  };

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
          simulation={simulationForEmail}
          locale={locale}
          startedAt={startedAt}
          onHover={handleHover}
        />

        <ButtonSet
          buttonSet={buttonSet}
          onDecision={handleDecision}
          onContextAction={handleContextAction}
          checkedContext={checkedCtx}
          startedAt={startedAt}
          disabled={submitting}
        />

        {submitting && (
          <div style={{
            marginTop: "1rem",
            fontSize: "0.75rem",
            color: "#9CA3AF",
            fontFamily: "var(--f-mono)",
          }}>
            {t("simulation.submit_decision")}
          </div>
        )}
      </div>
    </div>
  );
}

// ─── ParticipantReportView ────────────────────────────────────────────────────
// Versión del ReportView que usa GET /sim/sessions/{id}/report (cookie auth)

import { useState as useStateR, useEffect as useEffectR } from "react";
import type { ReportResponse } from "../../api/types";

function ParticipantReportView({
  sessionId,
  locale,
}: {
  sessionId: string;
  locale: "es" | "en";
}) {
  const [state, setStateR] = useStateR<
    | { phase: "loading" }
    | { phase: "ready"; data: ReportResponse }
    | { phase: "error"; message: string }
  >({ phase: "loading" });
  const [attempt, setAttempt] = useStateR(0);

  useEffectR(() => {
    let cancelled = false;
    setStateR({ phase: "loading" });

    apiFetch<ReportResponse>(`/sim/sessions/${sessionId}/report`)
      .then((data) => { if (!cancelled) setStateR({ phase: "ready", data }); })
      .catch((err) => { if (!cancelled) setStateR({ phase: "error", message: String(err.message) }); });

    return () => { cancelled = true; };
  }, [sessionId, attempt]);

  if (state.phase === "loading") {
    return (
      <LoadingScreen
        background="#FFFFFF"
        label={locale === "es" ? "Cargando análisis…" : "Loading analysis…"}
      />
    );
  }

  if (state.phase === "error") {
    return (
      <ErrorScreen
        message={state.message}
        // Re-fetch en la misma sesión: recargar la página perdería
        // lastSessionId y dejaría el reporte inaccesible.
        onRetry={() => setAttempt((n) => n + 1)}
      />
    );
  }

  return <ReportView data={state.data} />;
}
