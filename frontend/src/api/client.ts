/**
 * Janus API client — typed, no floats, all Decimal fields as strings.
 *
 * Base URL is "/api/v1" — proxied by Vite in dev, same-origin in prod.
 * All methods throw ApiClientError on non-2xx responses.
 */

import type {
  CaseResponse,
  SessionCreateRequest,
  SessionCreateResponse,
  PublicSessionV1,
} from "./types";

const BASE = "/api/v1";

// ---------------------------------------------------------------------------
// Error
// ---------------------------------------------------------------------------

export class ApiClientError extends Error {
  constructor(
    public readonly status: number,
    public readonly detail: string,
  ) {
    super(`API ${status}: ${detail}`);
    this.name = "ApiClientError";
  }
}

// ---------------------------------------------------------------------------
// Internal fetch wrapper
// ---------------------------------------------------------------------------

async function _fetch<T>(
  method: "GET" | "POST",
  path: string,
  body?: unknown,
): Promise<T> {
  const init: RequestInit = {
    method,
    headers: { "Content-Type": "application/json" },
  };
  if (body !== undefined) {
    init.body = JSON.stringify(body);
  }

  const res = await fetch(`${BASE}${path}`, init);

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const err = (await res.json()) as { detail?: string };
      if (err.detail) detail = err.detail;
    } catch {
      // ignore parse error — keep generic detail
    }
    throw new ApiClientError(res.status, detail);
  }

  return res.json() as Promise<T>;
}

// ---------------------------------------------------------------------------
// Cases
// ---------------------------------------------------------------------------

export function getCase(caseId: string): Promise<CaseResponse> {
  return _fetch<CaseResponse>("GET", `/cases/${encodeURIComponent(caseId)}`);
}

// ---------------------------------------------------------------------------
// Sessions
// ---------------------------------------------------------------------------

export function createSession(
  req: SessionCreateRequest,
): Promise<SessionCreateResponse> {
  return _fetch<SessionCreateResponse>("POST", "/sessions", req);
}

export function getSession(sessionId: string): Promise<PublicSessionV1> {
  return _fetch<PublicSessionV1>(
    "GET",
    `/sessions/${encodeURIComponent(sessionId)}`,
  );
}

// ---------------------------------------------------------------------------
// Reports
// ---------------------------------------------------------------------------
// El reporte narrado se obtiene según el rol del caller:
//   - Participante: GET /sim/sessions/{id}/report (cookie) — ver TokenFlow.
//   - Admin: POST /sessions/{id}/report (Clerk org admin).
// No hay helper genérico acá a propósito: cada flujo usa su auth.
