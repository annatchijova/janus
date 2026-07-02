/**
 * SimulationEmail — email con chrome de cliente de correo real.
 *
 * El usuario tiene que estar en modo "leyendo email",
 * no en modo "siendo evaluado". El diseño replica Gmail
 * intencionalmente: avatar con iniciales, subject como título,
 * remitente + timestamp en la misma fila.
 *
 * Ruta: src/components/simulation/SimulationEmail.tsx
 *
 * Eventos:
 *   onHover(offsetMs) — dispara una sola vez al entrar al body (HOVER_BODY)
 */

import { useRef } from "react";
import type { CaseSimulation } from "../../api/types";

interface Props {
  simulation: CaseSimulation;
  locale: "es" | "en";
  startedAt: number;
  onHover: (offsetMs: number) => void;
}

/* ── Helpers ──────────────────────────────────────────────────────────────── */

const DAY_NAMES: Record<string, { es: string; en: string }> = {
  monday:    { es: "Lunes",      en: "Monday"    },
  tuesday:   { es: "Martes",     en: "Tuesday"   },
  wednesday: { es: "Miércoles",  en: "Wednesday" },
  thursday:  { es: "Jueves",     en: "Thursday"  },
  friday:    { es: "Viernes",    en: "Friday"    },
  saturday:  { es: "Sábado",     en: "Saturday"  },
  sunday:    { es: "Domingo",    en: "Sunday"    },
};

function getInitials(name: string): string {
  return name
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0].toUpperCase())
    .join("");
}

/* ── Avatar ───────────────────────────────────────────────────────────────── */

function Avatar({ initials }: { initials: string }) {
  return (
    <div
      style={{
        width: "40px",
        height: "40px",
        borderRadius: "50%",
        background: "var(--email-avatar)",
        color: "#FFFFFF",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        fontSize: "0.82rem",
        fontWeight: 500,
        flexShrink: 0,
        fontFamily: "var(--f-sys)",
        userSelect: "none",
      }}
    >
      {initials}
    </div>
  );
}

/* ── SimulationEmail ──────────────────────────────────────────────────────── */

export default function SimulationEmail({
  simulation,
  locale,
  startedAt,
  onHover,
}: Props) {
  const hovered = useRef(false);
  const { email, sender, timing_context } = simulation;

  const subject    = email.subject[locale];
  const body       = email.body[locale];
  const fromAddr   = email.from_address[locale];
  const role       = sender.role[locale];
  const initials   = getInitials(sender.display_name);

  // Extraer día y hora del timing_context (Record<string, unknown>).
  const tc = timing_context as {
    day_of_week?: string;
    time_local?: string;
  };
  const rawDay  = (tc.day_of_week ?? "").toLowerCase();
  const timeStr = tc.time_local ?? "";
  const dayName = rawDay
    ? (DAY_NAMES[rawDay]?.[locale] ?? rawDay)
    : "";
  const timestamp = dayName && timeStr
    ? `${dayName}, ${timeStr}`
    : timeStr || dayName;

  function handleMouseEnter() {
    if (!hovered.current) {
      hovered.current = true;
      onHover(Date.now() - startedAt);
    }
  }

  return (
    <div
      style={{
        background: "var(--email-body)",
        border: "1px solid var(--email-border)",
        borderRadius: "8px",
        overflow: "hidden",
        marginBottom: "1rem",
        fontFamily: "var(--f-sys)",
      }}
    >
      {/* ── Cabecera ─────────────────────────────────────────────────────── */}
      <div
        style={{
          padding: "1.25rem 1.5rem 1rem",
          borderBottom: "1px solid var(--email-border)",
        }}
      >
        {/* Subject */}
        <h2
          style={{
            fontSize: "1.1rem",
            fontWeight: 600,
            color: "var(--email-text)",
            marginBottom: "1rem",
            lineHeight: 1.3,
          }}
        >
          {subject}
        </h2>

        {/* Fila remitente */}
        <div style={{ display: "flex", alignItems: "flex-start", gap: "0.75rem" }}>
          <Avatar initials={initials} />
          <div style={{ flex: 1, minWidth: 0 }}>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "baseline",
                gap: "0.5rem",
                flexWrap: "wrap",
              }}
            >
              {/* Nombre + dirección */}
              <div>
                <span
                  style={{
                    fontWeight: 600,
                    color: "var(--email-text)",
                    fontSize: "0.88rem",
                  }}
                >
                  {email.from_display}
                </span>
                <span
                  style={{
                    color: "var(--email-text2)",
                    fontSize: "0.78rem",
                    marginLeft: "0.4rem",
                  }}
                >
                  &lt;{fromAddr}&gt;
                </span>
              </div>

              {/* Timestamp */}
              {timestamp && (
                <span
                  style={{
                    color: "var(--email-text2)",
                    fontSize: "0.78rem",
                    whiteSpace: "nowrap",
                    flexShrink: 0,
                  }}
                >
                  {timestamp}
                </span>
              )}
            </div>

            {/* Rol — label secundario */}
            {role && (
              <div
                style={{
                  fontSize: "0.78rem",
                  color: "var(--email-text2)",
                  marginTop: "0.15rem",
                }}
              >
                {role}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* ── Body ─────────────────────────────────────────────────────────── */}
      <div
        onMouseEnter={handleMouseEnter}
        style={{
          padding: "1.5rem",
          color: "var(--email-text)",
          lineHeight: 1.7,
          fontSize: "0.9rem",
          whiteSpace: "pre-wrap",
          wordBreak: "break-word",
        }}
      >
        {body}
      </div>
    </div>
  );
}
