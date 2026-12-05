/**
 * Janus API — TypeScript types mirroring backend Pydantic schemas.
 *
 * Invariants inherited from backend:
 * - All Decimal fields are strings (never number). No floats anywhere.
 * - All timestamps are ISO 8601 strings.
 * - Nullable fields are T | null.
 */

// ---------------------------------------------------------------------------
// Cases
// ---------------------------------------------------------------------------

export interface CaseValidation {
  sha256_valid: boolean;
  context_graph_valid: boolean;
  decision_tree_complete: boolean;
  engine_compatible: boolean;
}

export interface LocalizedStr {
  es: string;
  en: string;
}

export interface CaseSimulation {
  channel: string;
  timing_context: Record<string, unknown>;
  sender: {
    display_name: string;
    role: LocalizedStr;
    is_fabricated: boolean;
  };
  email: {
    subject: LocalizedStr;
    body: LocalizedStr;
    from_display: string;
    from_address: LocalizedStr;
  };
}

export interface CaseBranch {
  trigger: string;          // button code that routes to this branch
  behavioral_profile: string;
  action_safety: number;
  gap: string | null;
}

export interface ButtonDef {
  code: string;
  label: LocalizedStr;
}

/** Botón de verificación (CTX): puede revelar información al usarse. */
export interface ContextButtonDef extends ButtonDef {
  reveals?: LocalizedStr | null;
}

export interface CaseResponse {
  case_id: string;
  schema_version: string;
  engine_compatibility: string;
  engine_version: string;
  sha256: string;
  context_graph_hash: string;
  category: string;       // "MALICIOSO" | "BENIGNO" | "AMBIGUO"
  difficulty: string;     // "BAJO" | "MEDIO" | "ALTO"
  context_graph: Record<string, unknown>;
  simulation: CaseSimulation;
  decision_tree: Record<string, CaseBranch>;
  button_set: {
    primary: ButtonDef[];
    context: ContextButtonDef[];
    decoy: ButtonDef[];
  };
  validation: CaseValidation;
}

// ---------------------------------------------------------------------------
// Sessions — POST
// ---------------------------------------------------------------------------

export interface RawEventIn {
  raw_type: string;
  offset_ms: number;
  payload?: Record<string, unknown>;
}

export interface SessionCreateRequest {
  case_id: string;
  user_id: string;
  /** No autoritativo: el servidor resuelve el branch desde los eventos. */
  decision_path?: string;
  events: RawEventIn[];
}

export interface DiucpAxes {
  verification_depth: number;
  action_safety: number;
  context_sensitivity: string;       // Decimal as string
  behavioral_consistency: string | null;
  silent_system_failure: boolean;
  diucp: string;                     // Decimal as string
}

export interface NoiseMetrics {
  total_events_received: number;
  canonical_event_count: number;
  invalid_event_count: number;
  invalid_event_rate: string;        // Decimal as string
  session_truncated: boolean;
  ui_dropoff_risk: string;           // "HIGH" | "MEDIUM" | "LOW"
  missing_event_probability: string; // Decimal as string
  validity_flags: string[];
}

export interface SessionCreateResponse {
  session_id: string;
  case_id: string;
  diucp: DiucpAxes;
  behavioral_profile: string;
  risk_tier: string;                 // "RESILIENT" | "OBSERVANT" | "UNCERTAIN" | "REQUIRES_TRAINING"
  trace_hash: string;
  engine_version: string;
  invalid_event_count: number;
  noise_metrics: NoiseMetrics;
}

// ---------------------------------------------------------------------------
// Sessions — GET one (public schema v1)
// ---------------------------------------------------------------------------

export interface DiucpResultV1 {
  spec_version: string;
  verification_depth: number;
  action_safety: number;
  context_sensitivity: string;
  behavioral_consistency: string | null;
  silent_system_failure: boolean;
  diucp: string;
  behavioral_profile: string;
  risk_tier: string;
}

export interface PublicSessionV1 {
  schema_version: string;
  session_metadata: {
    session_id: string;
    case_id: string;
    status: string;
    decision_path: string;
    started_at: string;
    completed_at: string | null;
  };
  diucp_result: DiucpResultV1 | null;
  event_summary: {
    total_canonical: number;
    has_decision_submit: boolean;
    verification_events: number;
    implicit_events: number;
  };
  context_snapshot: { case_hash: string };
  report_status: {
    is_reported: boolean;
    report_generated_at: string | null;
  };
  audit: {
    trace_hash: string | null;
    engine_version: string | null;
  };
}

// ---------------------------------------------------------------------------
// Report
// ---------------------------------------------------------------------------

export interface ReportSection {
  title_es: string;
  title_en: string;
  content_es: string;
  content_en: string;
}

export interface ReportResponse {
  session_id: string;
  report: Record<string, ReportSection>;  // "section_1" .. "section_5"
  behavioral_profile: string;
  diucp_summary: {
    verification_depth: number;
    action_safety: number;
    context_sensitivity: string;
    diucp: string;
    risk_tier: string;
  };
  system_notes: {
    silent_system_failure: boolean;
    behavioral_profile: string;
    confidence: string;
    engine_version: string;
    report_prompt_version: string;
  };
}

// ---------------------------------------------------------------------------
// API error
// ---------------------------------------------------------------------------

export interface ApiError {
  detail: string;
}
