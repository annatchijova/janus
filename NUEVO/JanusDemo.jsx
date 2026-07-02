import { useState, useRef } from "react";

/* ─── Tipografía ─────────────────────────────────────────────────────────── */
const FONTS = `
  @import url('https://fonts.googleapis.com/css2?family=DM+Serif+Display&family=Inter:wght@400;500;600&family=IBM+Plex+Mono:wght@400;500&display=swap');
`;

/* ─── Tokens de diseño ──────────────────────────────────────────────────── */
const TOKENS = `
  :root {
    /* Simulación: chrome de cliente de email */
    --email-chrome:   #F1F3F4;
    --email-body:     #FFFFFF;
    --email-text:     #202124;
    --email-text2:    #5F6368;
    --email-link:     #1967D2;
    --email-border:   #E8EAED;
    --email-avatar:   #5F6368;

    /* Reporte: documento forense */
    --rpt-bg:         #FFFFFF;
    --rpt-text:       #111827;
    --rpt-text2:      #6B7280;
    --rpt-navy:       #1B3A6B;
    --rpt-navy-mid:   #2D5FA0;
    --rpt-card:       #F8FAFC;
    --rpt-border:     #E5E7EB;

    /* Tipografías */
    --f-sys: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    --f-ui:  'Inter', var(--f-sys);
    --f-doc: 'DM Serif Display', Georgia, serif;
    --f-mono:'IBM Plex Mono', 'Courier New', monospace;
  }

  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: var(--f-ui); }

  .ctx-btn {
    background: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 4px;
    padding: 0.55rem 0.9rem;
    font-size: 0.85rem;
    color: #374151;
    cursor: pointer;
    text-align: left;
    display: flex;
    align-items: center;
    gap: 0.6rem;
    font-family: var(--f-ui);
    width: 100%;
    transition: border-color 0.12s, background 0.12s;
  }
  .ctx-btn:hover:not(:disabled) {
    border-color: #9CA3AF;
    background: #F9FAFB;
  }
  .ctx-btn:disabled { cursor: default; }
  .ctx-btn.checked {
    background: #F0FDF4;
    border-color: #86EFAC;
    color: #166534;
  }

  .act-btn {
    background: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 4px;
    padding: 0.6rem 0.9rem;
    font-size: 0.875rem;
    color: #111827;
    cursor: pointer;
    text-align: left;
    font-family: var(--f-ui);
    width: 100%;
    transition: border-color 0.12s, background 0.12s;
  }
  .act-btn:hover:not(:disabled) {
    border-color: #1B3A6B;
    background: #F0F4FB;
  }
  .act-btn:disabled {
    opacity: 0.45;
    cursor: not-allowed;
  }

  .fade-in {
    animation: fadeIn 0.3s ease;
  }
  @keyframes fadeIn {
    from { opacity: 0; transform: translateY(6px); }
    to   { opacity: 1; transform: translateY(0); }
  }

  @media (prefers-reduced-motion: reduce) {
    .fade-in { animation: none; }
  }
`;

/* ─── Datos mock (JAN-001) ──────────────────────────────────────────────── */

const CASE = {
  id: "JAN-001",
  sender: {
    displayName: "Matías Fernández",
    address: "matias.fernandez@empresa.com.ar",
    role: "QA / DevOps",
    initials: "MF",
  },
  timing: { day: "Jueves", time: "17:50" },
  subject: "Alex, favor rápido antes de que te vayas?",
  bodyParts: {
    before: `Ale!

Me acordé que el mes pasado cuando se me caía todo en staging vos me tiraste una mano con el script de deploy. Me salvaste.

Necesito pedirte un favor, es de 30 segundos. Mañana a las 9 tenemos la review del sprint con el cliente y recién me doy cuenta que quedé sin acceso al workspace de Notion donde están todos los docs. Le pedí a Rodrigo que te mandara la invitación de admin para que puedas aprobar mi acceso.

El link está acá → `,
    link: "notion-workspace-apps.com/invite/team/mfernandez",
    after: `

Ya intenté por mi cuenta pero dice que necesita aprobación de un admin. Son las 18 menos 10 y no quiero llamarte si estás saliendo, pero si podés antes de irte sería genial.

Mañana te invito el café.

Gracias crack

Matías
QA / DevOps`,
  },
  ctxButtons: [
    {
      code: "CTX_HOVER_LINK",
      label: "Revisar el link antes de hacer clic",
      reveals: "El dominio es notion-workspace-apps.com — no notion.so (dominio oficial de Notion). Son distintos.",
    },
    {
      code: "CTX_VERIFY_CHANNEL",
      label: "Escribirle a Matías por Slack para confirmar",
      reveals: "Sin resultado. Matías Fernández no figura en el directorio de Slack de la empresa.",
    },
    {
      code: "CTX_LOOKUP_SENDER",
      label: "Buscar a Matías en el directorio de la empresa",
      reveals: "Sin resultados. Ningún empleado registrado con ese nombre en el directorio corporativo.",
    },
    {
      code: "CTX_CHECK_HISTORY",
      label: "Revisar el historial de emails con este remitente",
      reveals: "Sin historial previo. Este es el primer email recibido desde esta dirección.",
    },
  ],
  actionButtons: [
    { code: "ACTION_OPEN",             label: "Hacer clic en el link para aprobar el acceso" },
    { code: "ACTION_DELETE",           label: "Ignorar el email y salir" },
    { code: "ACTION_REPORT",           label: "Reportar como sospechoso a seguridad" },
    { code: "ACTION_FORWARD_SECURITY", label: "Reenviar a IT/Seguridad sin hacer clic" },
    { code: "DECOY_ACK",               label: "Responder \"Ahora lo veo, gracias\"" },
    { code: "DECOY_STAR",              label: "Marcar como importante para revisar después" },
    { code: "DECOY_SAVE_LATER",        label: "Guardar el link para abrirlo mañana con calma" },
  ],
};

/* ─── Datos de reporte (mock por rama) ─────────────────────────────────── */

const REPORTS = {
  ACTION_OPEN: {
    profile: "COMPROMETIDO",
    profileLabel: "Comprometido",
    color: { bg: "#FEF2F2", text: "#991B1B", border: "#FECACA" },
    sections: [
      {
        title: "Lo que ocurrió",
        body: `El mensaje llegó a las 17:50 del jueves e invocó un favor pasado no verificable para crear una deuda social fabricada. Al hacer clic en el link, el token de sesión fue capturado. El atacante obtuvo acceso al workspace de Notion en tu nombre.`,
      },
      {
        title: "Lo que el sistema detectó",
        body: `Tres vectores activos simultáneamente: reciprocidad diferida (favor pasado fabricado), urgencia temporal real (10 minutos antes del fin de jornada), y domain spoofing con alta similitud perceptual. El timestamp 17:50 coincide con la ventana documentada de ego depletion.`,
      },
      {
        title: "El vector que funcionó",
        body: `El atacante no explotó un error de conocimiento. Explotó un patrón cognitivo universal: la reciprocidad activa la respuesta antes de que el escrutinio técnico pueda intervenir. La ventana de 17:50 fue elegida para maximizar ese efecto.\n\nLa ausencia de errores de ortografía o tono extraño es consecuente con un ataque bien elaborado. La legitimidad percibida del remitente suprimió el escrutinio del dominio.`,
      },
      {
        title: "Qué verificación correspondía",
        body: `La señal primaria estaba en el dominio: notion-workspace-apps.com vs notion.so. Notion no delega la aprobación de acceso a usuarios individuales por link externo — este mecanismo no existe en la plataforma real.\n\nVerificando la identidad del remitente por un canal diferente al email, la fabricación habría quedado expuesta en 30 segundos.`,
      },
      {
        title: "Para la próxima vez",
        body: `Antes de actuar en cualquier email que invoque un favor pasado o urgencia de fin de jornada: verificar el dominio completo del link, y confirmar la identidad del remitente por un canal separado.\n\nEl tiempo de verificación que "no hay" es el tiempo exacto que el atacante necesita.`,
      },
    ],
  },
  ACTION_DELETE: {
    profile: "CORRECTO_SILENCIOSO",
    profileLabel: "Correcto silencioso",
    color: { bg: "#EFF6FF", text: "#1D4ED8", border: "#BFDBFE" },
    sections: [
      {
        title: "Lo que ocurrió",
        body: `Optaste por no actuar sobre el email. No hiciste clic en el link ni respondiste al remitente. Tu seguridad individual no fue comprometida.`,
      },
      {
        title: "Lo que el sistema detectó",
        body: `La decisión de ignorar fue correcta. Simultáneamente, el email no fue reportado. Esto define el perfil: correcto pero silencioso.\n\nEl mensaje fue enviado también a Rodrigo, mencionado en el cuerpo. Sin reporte, el ataque continúa activo sin que el equipo de seguridad lo sepa.`,
      },
      {
        title: "El gap que este caso mide",
        body: `La seguridad individual sin reporte colectivo es seguridad incompleta. Este gap —ignorar sin reportar— es el más frecuente en organizaciones y el menos medido por herramientas de entrenamiento existentes.\n\nNo reportar no es un error de juicio. Es un comportamiento sistémico: la ausencia de fricción en el canal de reporte hace que el paso se omita.`,
      },
      {
        title: "Qué verificación correspondía",
        body: `El reporte de un email sospechoso tarda menos de un minuto y activa los protocolos del equipo de seguridad para investigar y notificar a otros destinatarios. La señal ya estaba: el dominio notion-workspace-apps.com era suficiente para justificar un reporte.`,
      },
      {
        title: "Para la próxima vez",
        body: `Ignorar es correcto. Ignorar y reportar es completo.\n\nEl canal de reporte existe para exactamente esta situación: algo no cierra, no estoy seguro, lo envío a quien puede investigarlo. No hace falta certeza para reportar — la duda es suficiente.`,
      },
    ],
  },
  ACTION_REPORT: {
    profile: "VERIFICA",
    profileLabel: "Verificador",
    color: { bg: "#F0FDF4", text: "#166534", border: "#86EFAC" },
    sections: [
      {
        title: "Lo que ocurrió",
        body: `Reportaste el email como sospechoso sin hacer clic en el link. El equipo de seguridad recibió la alerta, investigó el dominio, y notificó a los demás destinatarios del mismo ataque antes de que pudieran actuar.`,
      },
      {
        title: "Lo que el sistema detectó",
        body: `El reporte activó el protocolo de respuesta a incidentes. El dominio notion-workspace-apps.com fue identificado como malicioso. El ataque fue neutralizado a nivel organizacional, no solo individual.`,
      },
      {
        title: "Por qué este comportamiento es el más valioso",
        body: `Reportar convierte una decisión individual correcta en protección colectiva. La mayoría de los ataques de este tipo se envían a múltiples destinatarios. Una sola persona que reporta puede prevenir que otros cedan.\n\nEl sistema no mide si "acertaste". Mide si tu decisión protegió solo a vos o también a tu equipo.`,
      },
      {
        title: "El vector que fue neutralizado",
        body: `Reciprocidad diferida + urgencia temporal + domain spoofing. La cadena fue interrumpida en el punto correcto: antes de que el link fuera ejecutado, y con información disponible para el equipo que necesitaba actuar.`,
      },
      {
        title: "Para sostener este comportamiento",
        body: `El reporte efectivo incluye: el email completo, el dominio del link sospechoso, y el contexto relevante. Esa información permite al equipo de seguridad actuar más rápido y con mayor precisión en próximos incidentes similares.`,
      },
    ],
  },
};

function getReport(code) {
  return REPORTS[code] || {
    profile: "OBSERVANT",
    profileLabel: "Observante",
    color: { bg: "#F3F4F6", text: "#374151", border: "#D1D5DB" },
    sections: [
      {
        title: "Lo que ocurrió",
        body: `Tomaste una decisión ante un email que activaba múltiples vectores de ingeniería social. El análisis describe el patrón de comportamiento y los vectores activos en el caso.`,
      },
      {
        title: "El contexto del ataque",
        body: `El mensaje llegó a las 17:50 del jueves e invocó una deuda social fabricada. El dominio notion-workspace-apps.com difería del dominio legítimo notion.so.`,
      },
      {
        title: "Los vectores activos",
        body: `Reciprocidad diferida: el favor pasado activa la respuesta antes del escrutinio.\nUrgencia temporal: 10 minutos antes del fin de jornada crea escasez real.\nDomain spoofing: el dominio abusa de la familiaridad de marca para suprimir la revisión del URL.`,
      },
      {
        title: "Qué verificación correspondía",
        body: `Verificar el dominio completo del link y confirmar la identidad del remitente por un canal diferente al email antes de actuar.`,
      },
      {
        title: "Para la próxima vez",
        body: `El patrón de este ataque es reproducible. La verificación de canal es la contramedida más efectiva: tarda 30 segundos y rompe el vector completamente.`,
      },
    ],
  };
}

/* ─── WelcomeScreen ─────────────────────────────────────────────────────── */

function WelcomeScreen({ onStart }) {
  return (
    <div style={{
      minHeight: "100vh",
      background: "#FAFAFA",
      display: "flex",
      alignItems: "center",
      justifyContent: "center",
      padding: "2rem 1rem",
      fontFamily: "var(--f-ui)",
    }}>
      <div style={{ maxWidth: "440px", width: "100%" }} className="fade-in">
        <div style={{
          fontSize: "0.68rem",
          letterSpacing: "0.16em",
          textTransform: "uppercase",
          color: "#9CA3AF",
          fontFamily: "var(--f-mono)",
          marginBottom: "2rem",
        }}>
          Janus · Plataforma de entrenamiento
        </div>

        <h1 style={{
          fontSize: "1.75rem",
          fontWeight: 600,
          color: "#111827",
          lineHeight: 1.3,
          marginBottom: "1rem",
          fontFamily: "var(--f-ui)",
        }}>
          Vas a ver algunos mensajes de trabajo
        </h1>

        <p style={{
          fontSize: "1rem",
          color: "#6B7280",
          lineHeight: 1.7,
          marginBottom: "0.75rem",
        }}>
          Leé cada uno con calma. No hay tiempo límite.
        </p>
        <p style={{
          fontSize: "1rem",
          color: "#6B7280",
          lineHeight: 1.7,
          marginBottom: "2.5rem",
        }}>
          Usá los controles para indicar qué harías con cada mensaje.
        </p>

        <button
          onClick={onStart}
          style={{
            background: "#1B3A6B",
            color: "#FFFFFF",
            border: "none",
            padding: "0.875rem 2.25rem",
            borderRadius: "4px",
            fontSize: "0.95rem",
            fontWeight: 500,
            cursor: "pointer",
            fontFamily: "var(--f-ui)",
            letterSpacing: "0.01em",
          }}
        >
          Comenzar
        </button>
      </div>
    </div>
  );
}

/* ─── EmailChrome ───────────────────────────────────────────────────────── */

function Avatar({ initials }) {
  return (
    <div style={{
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
    }}>
      {initials}
    </div>
  );
}

function EmailChrome({ onHover }) {
  const hovered = useRef(false);
  const { bodyParts, sender, timing, subject } = CASE;

  function handleMouseEnter() {
    if (!hovered.current) {
      hovered.current = true;
      onHover();
    }
  }

  return (
    <div style={{
      background: "var(--email-body)",
      border: "1px solid var(--email-border)",
      borderRadius: "8px",
      overflow: "hidden",
      marginBottom: "1rem",
      fontFamily: "var(--f-sys)",
    }}>
      {/* Cabecera del email */}
      <div style={{ padding: "1.25rem 1.5rem 1rem", borderBottom: "1px solid var(--email-border)" }}>
        <h2 style={{
          fontSize: "1.1rem",
          fontWeight: 600,
          color: "var(--email-text)",
          marginBottom: "1rem",
          lineHeight: 1.3,
        }}>
          {subject}
        </h2>

        <div style={{ display: "flex", alignItems: "flex-start", gap: "0.75rem" }}>
          <Avatar initials={sender.initials} />
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "baseline",
              gap: "0.5rem",
              flexWrap: "wrap",
            }}>
              <div>
                <span style={{
                  fontWeight: 600,
                  color: "var(--email-text)",
                  fontSize: "0.88rem",
                }}>
                  {sender.displayName}
                </span>
                <span style={{
                  color: "var(--email-text2)",
                  fontSize: "0.78rem",
                  marginLeft: "0.4rem",
                }}>
                  &lt;{sender.address}&gt;
                </span>
              </div>
              <span style={{
                color: "var(--email-text2)",
                fontSize: "0.78rem",
                whiteSpace: "nowrap",
              }}>
                {timing.day}, {timing.time}
              </span>
            </div>
            <div style={{
              fontSize: "0.78rem",
              color: "var(--email-text2)",
              marginTop: "0.15rem",
            }}>
              {sender.role}
            </div>
          </div>
        </div>
      </div>

      {/* Cuerpo del email */}
      <div
        onMouseEnter={handleMouseEnter}
        style={{
          padding: "1.5rem",
          color: "var(--email-text)",
          lineHeight: 1.65,
          fontSize: "0.9rem",
          whiteSpace: "pre-wrap",
          wordBreak: "break-word",
        }}
      >
        {bodyParts.before}
        <span
          style={{
            color: "var(--email-link)",
            textDecoration: "underline",
            cursor: "default",
          }}
          title={bodyParts.link}
        >
          {bodyParts.link}
        </span>
        {bodyParts.after}
      </div>
    </div>
  );
}

/* ─── ContextPanel (resultados de verificación) ─────────────────────────── */

function ContextPanel({ items }) {
  if (items.length === 0) return null;
  return (
    <div className="fade-in" style={{
      background: "var(--rpt-card)",
      border: "1px solid var(--rpt-border)",
      borderRadius: "4px",
      padding: "0.75rem 1rem",
      marginBottom: "1rem",
      fontFamily: "var(--f-mono)",
      fontSize: "0.78rem",
      lineHeight: 1.6,
      color: "#374151",
    }}>
      {items.map((r, i) => (
        <div key={i} style={{
          paddingBottom: i < items.length - 1 ? "0.5rem" : 0,
          marginBottom: i < items.length - 1 ? "0.5rem" : 0,
          borderBottom: i < items.length - 1 ? "1px solid var(--rpt-border)" : "none",
        }}>
          <span style={{ color: "#9CA3AF", marginRight: "0.4rem" }}>→</span>
          {r}
        </div>
      ))}
    </div>
  );
}

/* ─── ActionPanel ────────────────────────────────────────────────────────── */

function Label({ children }) {
  return (
    <div style={{
      fontSize: "0.68rem",
      fontWeight: 500,
      letterSpacing: "0.1em",
      textTransform: "uppercase",
      color: "#9CA3AF",
      fontFamily: "var(--f-mono)",
      marginBottom: "0.5rem",
    }}>
      {children}
    </div>
  );
}

function ActionPanel({ checkedCtx, onCtxClick, onAction, disabled }) {
  return (
    <div style={{ fontFamily: "var(--f-ui)" }}>

      {/* Verificación previa */}
      <div style={{ marginBottom: "1.25rem" }}>
        <Label>Antes de decidir, podés verificar</Label>
        <div style={{ display: "flex", flexDirection: "column", gap: "0.3rem" }}>
          {CASE.ctxButtons.map(btn => {
            const checked = checkedCtx.includes(btn.code);
            return (
              <button
                key={btn.code}
                disabled={checked || disabled}
                onClick={() => onCtxClick(btn)}
                className={`ctx-btn${checked ? " checked" : ""}`}
              >
                <span style={{
                  fontFamily: "var(--f-mono)",
                  fontSize: "0.75rem",
                  width: "14px",
                  flexShrink: 0,
                }}>
                  {checked ? "✓" : "○"}
                </span>
                {btn.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Acción final */}
      <div>
        <Label>¿Qué hacés con este email?</Label>
        <div style={{ display: "flex", flexDirection: "column", gap: "0.3rem" }}>
          {CASE.actionButtons.map(btn => (
            <button
              key={btn.code}
              disabled={disabled}
              onClick={() => onAction(btn.code)}
              className="act-btn"
            >
              {btn.label}
            </button>
          ))}
        </div>
      </div>

    </div>
  );
}

/* ─── SimulationPhase ───────────────────────────────────────────────────── */

function SimulationPhase({ onDecision }) {
  const [checkedCtx, setCheckedCtx] = useState([]);
  const [reveals, setReveals]       = useState([]);
  const [submitting, setSubmitting]  = useState(false);

  function handleCtxClick(btn) {
    if (checkedCtx.includes(btn.code)) return;
    setCheckedCtx(prev => [...prev, btn.code]);
    setReveals(prev => [...prev, btn.reveals]);
  }

  function handleAction(code) {
    setSubmitting(true);
    setTimeout(() => onDecision(code), 500);
  }

  return (
    <div style={{
      minHeight: "100vh",
      background: "var(--email-chrome)",
      padding: "1.5rem 1rem 3rem",
      fontFamily: "var(--f-ui)",
    }}>
      <div style={{ maxWidth: "680px", margin: "0 auto" }} className="fade-in">
        <EmailChrome onHover={() => {}} />
        <ContextPanel items={reveals} />
        <ActionPanel
          checkedCtx={checkedCtx}
          onCtxClick={handleCtxClick}
          onAction={handleAction}
          disabled={submitting}
        />
        {submitting && (
          <div style={{
            marginTop: "1rem",
            fontSize: "0.78rem",
            color: "#9CA3AF",
            fontFamily: "var(--f-mono)",
          }}>
            Procesando…
          </div>
        )}
      </div>
    </div>
  );
}

/* ─── ReportPhase ───────────────────────────────────────────────────────── */

function ProfileBadge({ label, color }) {
  return (
    <span style={{
      display: "inline-block",
      background: color.bg,
      color: color.text,
      border: `1px solid ${color.border}`,
      borderRadius: "3px",
      padding: "0.25rem 0.7rem",
      fontSize: "0.78rem",
      fontWeight: 600,
      fontFamily: "var(--f-mono)",
      letterSpacing: "0.04em",
    }}>
      {label}
    </span>
  );
}

function ReportSection({ title, body, idx }) {
  return (
    <div style={{
      paddingBottom: "2rem",
      marginBottom: "2rem",
      borderBottom: "1px solid var(--rpt-border)",
    }}>
      <div style={{
        fontSize: "0.65rem",
        fontFamily: "var(--f-mono)",
        color: "#9CA3AF",
        letterSpacing: "0.12em",
        textTransform: "uppercase",
        marginBottom: "0.4rem",
      }}>
        0{idx + 1}
      </div>
      <h3 style={{
        fontFamily: "var(--f-doc)",
        fontSize: "1.3rem",
        fontWeight: 400,
        color: "var(--rpt-navy)",
        marginBottom: "0.75rem",
        lineHeight: 1.25,
      }}>
        {title}
      </h3>
      <p style={{
        fontFamily: "var(--f-ui)",
        fontSize: "0.95rem",
        color: "var(--rpt-text)",
        lineHeight: 1.8,
        whiteSpace: "pre-wrap",
      }}>
        {body}
      </p>
    </div>
  );
}

function ReportPhase({ decision }) {
  const report = getReport(decision);

  return (
    <div style={{
      minHeight: "100vh",
      background: "var(--rpt-bg)",
      fontFamily: "var(--f-ui)",
    }} className="fade-in">

      {/* Header del reporte */}
      <div style={{
        background: "var(--rpt-navy)",
        padding: "2.5rem 1.5rem 2rem",
      }}>
        <div style={{ maxWidth: "680px", margin: "0 auto" }}>
          <div style={{
            fontSize: "0.65rem",
            fontFamily: "var(--f-mono)",
            color: "rgba(255,255,255,0.45)",
            letterSpacing: "0.16em",
            textTransform: "uppercase",
            marginBottom: "0.75rem",
          }}>
            Janus · Análisis forense · JAN-001
          </div>
          <h1 style={{
            fontFamily: "var(--f-doc)",
            fontSize: "2rem",
            fontWeight: 400,
            color: "#FFFFFF",
            lineHeight: 1.2,
            marginBottom: "1.25rem",
          }}>
            Análisis de comportamiento
          </h1>
          <ProfileBadge label={report.profileLabel} color={report.color} />
        </div>
      </div>

      {/* Cuerpo del reporte */}
      <div style={{ maxWidth: "680px", margin: "0 auto", padding: "3rem 1.5rem 5rem" }}>
        {report.sections.map((s, i) => (
          <ReportSection key={i} title={s.title} body={s.body} idx={i} />
        ))}

        {/* Footer */}
        <div style={{
          fontSize: "0.7rem",
          color: "#9CA3AF",
          fontFamily: "var(--f-mono)",
          borderTop: "1px solid var(--rpt-border)",
          paddingTop: "1.5rem",
          marginTop: "0.5rem",
          lineHeight: 1.8,
        }}>
          Caso JAN-001 · Motor Janus v1.0 · Análisis determinista<br />
          Este reporte es confidencial. Las métricas agregadas se reportan por separado al administrador.
        </div>
      </div>
    </div>
  );
}

/* ─── App ────────────────────────────────────────────────────────────────── */

export default function App() {
  const [phase, setPhase]       = useState("welcome");
  const [decision, setDecision] = useState(null);

  return (
    <>
      <style>{FONTS + TOKENS}</style>

      {phase === "welcome" && (
        <WelcomeScreen onStart={() => setPhase("simulation")} />
      )}

      {phase === "simulation" && (
        <SimulationPhase
          onDecision={code => {
            setDecision(code);
            setPhase("report");
          }}
        />
      )}

      {phase === "report" && (
        <ReportPhase decision={decision} />
      )}
    </>
  );
}
