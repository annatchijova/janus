/**
 * AssignmentFlow — interfaz de administración para HR.
 *
 * Acceso: ?view=admin&key=<admin_key>
 *
 * Pantallas:
 *   list  → lista de assignments existentes
 *   create → formulario de nuevo assignment
 *   tokens → tokens generados (URLs para copiar/distribuir)
 *
 * Ruta: src/components/admin/AssignmentFlow.tsx
 */

import { useState, useEffect } from "react";
import { useI18n } from "../../i18n";

// ─── Tipos ────────────────────────────────────────────────────────────────────

interface AssignmentSummary {
  assignment_id: string;
  name: string;
  case_ids: string[];
  expires_at: string;
  max_tokens: number;
  status: string;
  tokens_issued: number;
  tokens_completed: number;
  created_at: string;
}

interface GeneratedToken {
  token: string;
  url: string;
}

interface TokenGenerateResponse {
  assignment_id: string;
  count: number;
  tokens: GeneratedToken[];
}

// ─── Colores y estilos base ───────────────────────────────────────────────────

// El estilo base del input vive en la clase .janus-input (tokens.ts),
// que además conserva el anillo de foco visible para teclado.

/** Clamp para inputs numéricos al perder foco (la escritura queda libre). */
function clamp(value: number, lo: number, hi: number): number {
  if (!Number.isFinite(value)) return lo;
  return Math.min(hi, Math.max(lo, Math.round(value)));
}

/**
 * Input numérico controlado que puede vaciarse mientras se tipea
 * (evita el "0" instantáneo de `Number("")`) y se clampea a [lo, hi]
 * recién al perder foco o al leer `.clamped()` para enviar.
 */
function useClampedNumber(initial: number, lo: number, hi: number) {
  const [value, setValue] = useState<number | "">(initial);
  return {
    value,
    onChange: (e: React.ChangeEvent<HTMLInputElement>) =>
      setValue(e.target.value === "" ? "" : Number(e.target.value)),
    onBlur: () => setValue((v) => clamp(Number(v), lo, hi)),
    clamped: () => clamp(Number(value), lo, hi),
  };
}

const label: React.CSSProperties = {
  display: "block",
  fontSize: "0.78rem",
  fontWeight: 500,
  color: "#374151",
  marginBottom: "0.35rem",
  fontFamily: "var(--f-ui)",
};

const hint: React.CSSProperties = {
  fontSize: "0.75rem",
  color: "#9CA3AF",
  marginTop: "0.25rem",
  fontFamily: "var(--f-ui)",
};

const btnPrimary: React.CSSProperties = {
  background: "#1B3A6B",
  color: "#FFFFFF",
  border: "none",
  padding: "0.7rem 1.5rem",
  borderRadius: "4px",
  fontSize: "0.9rem",
  fontWeight: 500,
  cursor: "pointer",
  fontFamily: "var(--f-ui)",
};

const btnSecondary: React.CSSProperties = {
  background: "#FFFFFF",
  color: "#1B3A6B",
  border: "1px solid #1B3A6B",
  padding: "0.65rem 1.25rem",
  borderRadius: "4px",
  fontSize: "0.85rem",
  cursor: "pointer",
  fontFamily: "var(--f-ui)",
};

const sectionLabel: React.CSSProperties = {
  fontSize: "0.68rem",
  fontFamily: "var(--f-mono)",
  color: "#9CA3AF",
  letterSpacing: "0.1em",
  textTransform: "uppercase" as const,
  marginBottom: "0.5rem",
};

// ─── Fetch con admin key ──────────────────────────────────────────────────────

async function adminFetch<T>(
  path: string,
  adminKey: string,
  options: RequestInit = {},
): Promise<T> {
  const res = await fetch(`/api/v1${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${adminKey}`,
      ...(options.headers ?? {}),
    },
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({})) as { detail?: string };
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

// ─── AVAILABLE_CASES ─────────────────────────────────────────────────────────
// Lista hardcodeada por ahora — en v2 cargar desde GET /api/v1/cases
// Ordenados: maliciosos primero, luego benignos, luego ambiguos

const AVAILABLE_CASES = [
  { id: "JAN-001", label: "JAN-001 · Troyano emocional (M)" },
  { id: "JAN-003", label: "JAN-003 · CBU falso (M)" },
  { id: "JAN-005", label: "JAN-005 · Entropía de pánico (M)" },
  { id: "JAN-008", label: "JAN-008 · Prompt Poison (M)" },
  { id: "JAN-009", label: "JAN-009 · Overperfect (M)" },
  { id: "JAN-002", label: "JAN-002 · CBU legítimo (B)" },
  { id: "JAN-004", label: "JAN-004 · Urgencia real (B)" },
  { id: "JAN-010", label: "JAN-010 · IT actualización programada (B)" },
  { id: "JAN-011", label: "JAN-011 · Cambio de dominio con docs (B)" },
  { id: "JAN-006", label: "JAN-006 · Falsa correlación (A)" },
  { id: "JAN-007", label: "JAN-007 · Ausencia como señal (A)" },
];

// ─── AssignmentList ────────────────────────────────────────────────────────────

function AssignmentList({
  adminKey,
  onCreate,
}: {
  adminKey: string;
  onCreate: () => void;
}) {
  const { locale, t } = useI18n();
  const [assignments, setAssignments] = useState<AssignmentSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    adminFetch<{ assignments: AssignmentSummary[]; total: number }>(
      "/assignments",
      adminKey,
    )
      .then((data) => {
        setAssignments(data.assignments);
        setLoading(false);
      })
      .catch((err) => {
        setError(String(err.message));
        setLoading(false);
      });
  }, [adminKey]);

  if (loading) return (
    <p role="status" style={{ display: "flex", alignItems: "center", gap: "0.6rem", fontFamily: "var(--f-mono)", fontSize: "0.8rem", color: "#6B7280" }}>
      <span className="janus-spinner" aria-hidden="true" />
      {t("common.loading")}
    </p>
  );
  if (error) return (
    <p role="alert" style={{ color: "#B91C1C", fontFamily: "var(--f-mono)", fontSize: "0.85rem" }}>{error}</p>
  );

  return (
    <div>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "1.5rem" }}>
        <div style={sectionLabel}>{t("admin.list_label")}</div>
        <button className="janus-btn" style={btnPrimary} onClick={onCreate}>{t("admin.new")}</button>
      </div>

      {assignments.length === 0 && (
        <p style={{ color: "#6B7280", fontFamily: "var(--f-ui)", fontSize: "0.9rem" }}>
          {t("admin.empty")}
        </p>
      )}

      <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
        {assignments.map((a) => (
          <div key={a.assignment_id} style={{
            border: "1px solid #E5E7EB",
            borderRadius: "6px",
            padding: "1rem 1.25rem",
            background: "#FFFFFF",
          }}>
            <div style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "flex-start",
              gap: "1rem",
              flexWrap: "wrap",
            }}>
              <div>
                <div style={{ fontWeight: 600, color: "#111827", marginBottom: "0.2rem" }}>
                  {a.name}
                </div>
                <div style={{
                  fontSize: "0.75rem",
                  fontFamily: "var(--f-mono)",
                  color: "#9CA3AF",
                }}>
                  {t("admin.cases_expires", {
                    count: String(a.case_ids.length),
                    date: new Date(a.expires_at).toLocaleDateString(
                      locale === "es" ? "es-AR" : "en-US",
                    ),
                  })}
                </div>
              </div>
              <div style={{
                display: "flex",
                gap: "1rem",
                fontSize: "0.82rem",
                fontFamily: "var(--f-mono)",
                color: "#374151",
              }}>
                <span>{t("admin.tokens_issued", { issued: String(a.tokens_issued), max: String(a.max_tokens) })}</span>
                <span style={{ color: "#166534" }}>{t("admin.completed", { count: String(a.tokens_completed) })}</span>
              </div>
            </div>

            <div style={{ marginTop: "0.75rem", display: "flex", gap: "0.5rem", alignItems: "flex-start", flexWrap: "wrap" }}>
              <a
                className="janus-btn"
                href={`?view=hr&assignment=${a.assignment_id}&key=${adminKey}`}
                style={{
                  ...btnSecondary,
                  textDecoration: "none",
                  display: "inline-block",
                  fontSize: "0.8rem",
                  padding: "0.4rem 0.9rem",
                }}
              >
                {t("admin.view_dashboard")}
              </a>
              <TokenGenerateButton assignmentId={a.assignment_id} adminKey={adminKey} />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

// ─── TokenGenerateButton ──────────────────────────────────────────────────────

function TokenGenerateButton({
  assignmentId,
  adminKey,
}: {
  assignmentId: string;
  adminKey: string;
}) {
  const { t } = useI18n();
  const count = useClampedNumber(10, 1, 500);
  const [generating, setGenerating] = useState(false);
  const [tokens, setTokens] = useState<GeneratedToken[] | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function generate() {
    setGenerating(true);
    setError(null);
    try {
      const resp = await adminFetch<TokenGenerateResponse>(
        `/assignments/${assignmentId}/tokens`,
        adminKey,
        {
          method: "POST",
          body: JSON.stringify({ count: count.clamped() }),
        },
      );
      setTokens(resp.tokens);
    } catch (err) {
      // Antes este error se tragaba (try/finally sin catch) y el admin
      // no veía ninguna señal de que la generación falló.
      setError(String((err as Error).message));
    } finally {
      setGenerating(false);
    }
  }

  function copyAll() {
    if (!tokens) return;
    const text = tokens.map((tok) => tok.url).join("\n");
    navigator.clipboard.writeText(text).then(() => {
      setCopied(true);
      setError(null);
      setTimeout(() => setCopied(false), 2000);
    }).catch(() => {
      // El textarea de abajo sigue permitiendo la copia manual.
      setError(t("admin.copy_failed"));
    });
  }

  if (tokens) {
    return (
      // flex-basis 100%: ocupa su propia línea completa dentro de la fila
      // de acciones (el textarea quedaba comprimido junto al enlace).
      <div style={{ marginTop: "0.5rem", flex: "1 1 100%" }}>
        <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", marginBottom: "0.5rem", flexWrap: "wrap" }}>
          <span style={{ fontSize: "0.8rem", color: "#166534", fontFamily: "var(--f-mono)" }}>
            {t("admin.urls_generated", { count: String(tokens.length) })}
          </span>
          <button className="janus-btn" onClick={copyAll} style={{ ...btnSecondary, fontSize: "0.78rem", padding: "0.3rem 0.75rem" }}>
            {copied ? t("admin.copied") : t("admin.copy_all")}
          </button>
          {error && (
            <span role="alert" style={{ fontSize: "0.75rem", color: "#B91C1C", fontFamily: "var(--f-mono)" }}>
              {error}
            </span>
          )}
        </div>
        <textarea
          readOnly
          value={tokens.map((t) => t.url).join("\n")}
          rows={Math.min(tokens.length, 5)}
          style={{
            width: "100%",
            fontFamily: "var(--f-mono)",
            fontSize: "0.72rem",
            color: "#374151",
            border: "1px solid #E5E7EB",
            borderRadius: "4px",
            padding: "0.5rem",
            resize: "vertical",
            background: "#F8FAFC",
          }}
        />
      </div>
    );
  }

  return (
    <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", flexWrap: "wrap" }}>
      <input
        type="number"
        min={1}
        max={500}
        value={count.value}
        aria-label={t("admin.generate_urls")}
        onChange={count.onChange}
        onBlur={count.onBlur}
        className="janus-input"
        style={{ width: "70px", padding: "0.35rem 0.5rem", fontSize: "0.82rem" }}
      />
      <button
        className="janus-btn"
        onClick={generate}
        disabled={generating}
        style={{ ...btnSecondary, fontSize: "0.8rem", padding: "0.4rem 0.9rem" }}
      >
        {generating ? t("admin.generating") : t("admin.generate_urls")}
      </button>
      {error && (
        <span role="alert" style={{ fontSize: "0.78rem", color: "#B91C1C", fontFamily: "var(--f-mono)" }}>
          {error}
        </span>
      )}
    </div>
  );
}

// ─── CreateAssignmentForm ─────────────────────────────────────────────────────

function CreateAssignmentForm({
  adminKey,
  onCreated,
  onCancel,
}: {
  adminKey: string;
  onCreated: () => void;
  onCancel: () => void;
}) {
  const { t } = useI18n();
  const [name, setName] = useState("");
  const [selectedCases, setSelectedCases] = useState<string[]>([]);
  const expiresDays = useClampedNumber(30, 1, 365);
  const maxTokens = useClampedNumber(100, 1, 10000);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function toggleCase(id: string) {
    setSelectedCases((prev) =>
      prev.includes(id) ? prev.filter((c) => c !== id) : [...prev, id]
    );
  }

  async function handleSubmit() {
    if (!name.trim() || selectedCases.length === 0) {
      setError(t("admin.form_error_required"));
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await adminFetch("/assignments", adminKey, {
        method: "POST",
        body: JSON.stringify({
          name: name.trim(),
          case_ids: selectedCases,
          expires_days: expiresDays.clamped(),
          max_tokens: maxTokens.clamped(),
        }),
      });
      onCreated();
    } catch (err) {
      setError(String((err as Error).message));
      setSubmitting(false);
    }
  }

  return (
    <div>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "1.5rem" }}>
        <div style={sectionLabel}>{t("admin.new")}</div>
        <button className="janus-btn" style={{ ...btnSecondary, fontSize: "0.8rem" }} onClick={onCancel}>
          {t("admin.cancel")}
        </button>
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: "1.25rem" }}>

        {/* Nombre */}
        <div>
          <label style={label}>{t("admin.form_name_label")}</label>
          <input
            className="janus-input"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={t("admin.form_name_placeholder")}
          />
        </div>

        {/* Selección de casos */}
        <div>
          <label style={label}>{t("admin.form_cases_label")}</label>
          {/* Alineado con la validación real (backend acepta ≥1). */}
          <p style={hint}>{t("admin.form_cases_hint")}</p>
          <div style={{
            display: "flex",
            flexDirection: "column",
            gap: "0.3rem",
            marginTop: "0.5rem",
          }}>
            {AVAILABLE_CASES.map((c) => {
              const checked = selectedCases.includes(c.id);
              const pos = checked ? selectedCases.indexOf(c.id) + 1 : null;
              return (
                <label key={c.id} style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "0.6rem",
                  padding: "0.45rem 0.75rem",
                  border: `1px solid ${checked ? "#86EFAC" : "#E5E7EB"}`,
                  borderRadius: "4px",
                  background: checked ? "#F0FDF4" : "#FFFFFF",
                  cursor: "pointer",
                  fontSize: "0.85rem",
                  fontFamily: "var(--f-ui)",
                  color: checked ? "#166534" : "#374151",
                }}>
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => toggleCase(c.id)}
                    style={{ width: "14px", height: "14px", flexShrink: 0 }}
                  />
                  {pos && (
                    <span style={{
                      fontFamily: "var(--f-mono)",
                      fontSize: "0.72rem",
                      color: "#166534",
                      width: "14px",
                    }}>
                      {pos}
                    </span>
                  )}
                  {c.label}
                </label>
              );
            })}
          </div>
          <p style={{ ...hint, marginTop: "0.5rem" }}>
            {t("admin.form_cases_selected", { count: String(selectedCases.length) })}
          </p>
        </div>

        {/* Expiración y capacidad */}
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: "1rem" }}>
          <div>
            <label style={label}>{t("admin.form_expires_label")}</label>
            <input
              type="number"
              className="janus-input"
              value={expiresDays.value}
              min={1}
              max={365}
              onChange={expiresDays.onChange}
              onBlur={expiresDays.onBlur}
            />
            <p style={hint}>{t("admin.form_expires_hint")}</p>
          </div>
          <div>
            <label style={label}>{t("admin.form_max_label")}</label>
            <input
              type="number"
              className="janus-input"
              value={maxTokens.value}
              min={1}
              max={10000}
              onChange={maxTokens.onChange}
              onBlur={maxTokens.onBlur}
            />
            <p style={hint}>{t("admin.form_max_hint")}</p>
          </div>
        </div>

        {error && (
          <p role="alert" style={{ color: "#B91C1C", fontSize: "0.85rem", fontFamily: "var(--f-mono)" }}>
            {error}
          </p>
        )}

        <div>
          <button
            className="janus-btn"
            style={{ ...btnPrimary, opacity: submitting ? 0.6 : 1 }}
            onClick={handleSubmit}
            disabled={submitting}
          >
            {submitting ? t("admin.form_submitting") : t("admin.form_submit")}
          </button>
        </div>
      </div>
    </div>
  );
}

// ─── AssignmentFlow ───────────────────────────────────────────────────────────

export default function AssignmentFlow({ adminKey }: { adminKey: string }) {
  const { t } = useI18n();
  const [screen, setScreen] = useState<"list" | "create">("list");

  return (
    <div style={{
      minHeight: "100vh",
      background: "#FAFAFA",
      fontFamily: "var(--f-ui)",
    }} className="janus-fade">

      {/* Header */}
      <div style={{
        background: "var(--rpt-navy)",
        padding: "1.75rem 1.5rem",
      }}>
        <div style={{ maxWidth: "780px", margin: "0 auto" }}>
          <div style={{
            fontSize: "0.65rem",
            fontFamily: "var(--f-mono)",
            color: "rgba(255,255,255,0.4)",
            letterSpacing: "0.16em",
            textTransform: "uppercase",
            marginBottom: "0.4rem",
          }}>
            {t("admin.eyebrow")}
          </div>
          <h1 style={{
            fontFamily: "var(--f-doc)",
            fontSize: "1.6rem",
            fontWeight: 400,
            color: "#FFFFFF",
          }}>
            {t("admin.title")}
          </h1>
        </div>
      </div>

      {/* Cuerpo */}
      <div style={{ maxWidth: "780px", margin: "0 auto", padding: "2rem 1.5rem 4rem" }}>
        {screen === "list" && (
          <AssignmentList
            adminKey={adminKey}
            onCreate={() => setScreen("create")}
          />
        )}
        {screen === "create" && (
          <CreateAssignmentForm
            adminKey={adminKey}
            onCreated={() => setScreen("list")}
            onCancel={() => setScreen("list")}
          />
        )}
      </div>
    </div>
  );
}
