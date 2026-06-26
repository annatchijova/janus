/**
 * SimulationEmail — renders the simulated phishing/benign email.
 *
 * Fires onHover(offset_ms) when the mouse enters the email body,
 * used by SimulationView to record HOVER_BODY events.
 */

import { useRef } from "react";
import type { CaseSimulation } from "../../api/types";

interface Props {
  simulation: CaseSimulation;
  locale: "es" | "en";
  startedAt: number;   // Date.now() when the simulation started — for offset_ms
  onHover: (offsetMs: number) => void;
}

export default function SimulationEmail({ simulation, locale, startedAt, onHover }: Props) {
  const hovered = useRef(false);
  const { email, sender } = simulation;

  const subject  = email.subject[locale];
  const body     = email.body[locale];
  const fromAddr = email.from_address[locale];
  const role     = sender.role[locale];

  function handleMouseEnter() {
    if (!hovered.current) {
      hovered.current = true;
      onHover(Date.now() - startedAt);
    }
  }

  return (
    <div
      onMouseEnter={handleMouseEnter}
      style={{
        border: "1px solid #ccc",
        borderRadius: "4px",
        padding: "1rem 1.25rem",
        backgroundColor: "#fafafa",
        marginBottom: "1.5rem",
      }}
    >
      {/* Header */}
      <div style={{ marginBottom: "0.75rem", fontSize: "0.9rem", color: "#555" }}>
        <div>
          <strong>{locale === "es" ? "De" : "From"}:</strong>{" "}
          {email.from_display} &lt;{fromAddr}&gt;
        </div>
        <div>
          <strong>{locale === "es" ? "Rol" : "Role"}:</strong> {role}
        </div>
        <div>
          <strong>{locale === "es" ? "Asunto" : "Subject"}:</strong> {subject}
        </div>
      </div>

      <hr style={{ border: "none", borderTop: "1px solid #ddd", margin: "0.75rem 0" }} />

      {/* Body */}
      <div style={{ whiteSpace: "pre-wrap", lineHeight: 1.6 }}>
        {body}
      </div>
    </div>
  );
}
