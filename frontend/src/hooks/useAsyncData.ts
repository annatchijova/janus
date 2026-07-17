/**
 * useAsyncData — fetch-on-mount con reintento.
 *
 * Encapsula el patrón repetido en HRDashboard/ParticipantReportView:
 * estado loading/ready/error + contador de intento que retriggerea el
 * efecto. `retry()` reintenta sin recargar la página ni perder estado
 * ajeno al fetch.
 *
 * NO usar cuando el efecto de carga hace algo más que fetch+setState
 * (ver SimulationView: reinicia telemetría de la sesión, empuja un
 * evento EMAIL_OPEN, calcula startedAt) — forzarlo acá complicaría el
 * hook para un solo caso especial en vez de simplificar nada.
 *
 * Ruta: src/hooks/useAsyncData.ts
 */

import { useEffect, useState } from "react";

type AsyncDataState<T> =
  | { phase: "loading" }
  | { phase: "ready"; data: T }
  | { phase: "error"; message: string };

export function useAsyncData<T>(
  fetcher: () => Promise<T>,
  deps: unknown[],
): { state: AsyncDataState<T>; retry: () => void } {
  const [state, setState] = useState<AsyncDataState<T>>({ phase: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setState({ phase: "loading" });

    fetcher()
      .then((data) => { if (!cancelled) setState({ phase: "ready", data }); })
      .catch((err) => { if (!cancelled) setState({ phase: "error", message: String((err as Error).message) }); });

    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, attempt]);

  return { state, retry: () => setAttempt((n) => n + 1) };
}
