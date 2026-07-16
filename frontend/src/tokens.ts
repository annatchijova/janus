/**
 * tokens.ts — design tokens inyectados como <style> en App.tsx.
 *
 * Dos registros visuales deliberados:
 *   Simulación: chrome de cliente de email (Gmail)
 *   Reporte:    documento forense institucional
 *
 * Las clases .janus-* permiten :hover sin event listeners en JS.
 */

export const JANUS_STYLES = `
  /* ── Reset mínimo ─────────────────────────────────────── */
  *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: var(--f-ui); background: #FAFAFA; }

  /* ── Tokens ───────────────────────────────────────────── */
  :root {
    /* Simulación (Gmail chrome) */
    --email-chrome:  #F1F3F4;
    --email-body:    #FFFFFF;
    --email-text:    #202124;
    --email-text2:   #5F6368;
    --email-link:    #1967D2;
    --email-border:  #E8EAED;
    --email-avatar:  #5F6368;

    /* Reporte (documento forense) */
    --rpt-bg:        #FFFFFF;
    --rpt-page:      #FAFAFA;  /* fondo de página cuando el contenido es una tarjeta blanca */
    --rpt-text:      #111827;
    --rpt-text2:     #6B7280;
    --rpt-navy:      #1B3A6B;
    --rpt-card:      #F8FAFC;
    --rpt-border:    #E5E7EB;

    /* Tipografías */
    --f-sys: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    --f-ui:  'Inter', var(--f-sys);
    --f-doc: 'DM Serif Display', Georgia, serif;
    --f-mono:'IBM Plex Mono', 'Courier New', monospace;
  }

  /* ── Botones CTX ──────────────────────────────────────── */
  .janus-ctx-btn {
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
  .janus-ctx-btn:hover:not(:disabled):not(.checked) {
    border-color: #9CA3AF;
    background: #F9FAFB;
  }
  .janus-ctx-btn:disabled,
  .janus-ctx-btn.checked { cursor: default; }
  .janus-ctx-btn.checked {
    background: #F0FDF4;
    border-color: #86EFAC;
    color: #166534;
  }

  /* ── Nota revelada por un botón CTX ───────────────────── */
  .janus-reveal {
    background: #F0FDF4;
    border: 1px solid #BBF7D0;
    border-top: none;
    border-radius: 0 0 4px 4px;
    padding: 0.55rem 0.9rem 0.6rem 2.4rem;
    font-size: 0.82rem;
    color: #14532D;
    line-height: 1.55;
    font-family: var(--f-ui);
  }

  /* ── Botones de acción ────────────────────────────────── */
  .janus-act-btn {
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
  .janus-act-btn:hover:not(:disabled) {
    border-color: #1B3A6B;
    background: #F0F4FB;
  }
  .janus-act-btn:disabled { opacity: 0.45; cursor: not-allowed; }

  /* ── Botón inicio (welcome) ───────────────────────────── */
  .janus-start-btn {
    background: #1B3A6B;
    color: #FFFFFF;
    border: none;
    padding: 0.875rem 2.25rem;
    border-radius: 4px;
    font-size: 0.95rem;
    font-weight: 500;
    cursor: pointer;
    font-family: var(--f-ui);
    transition: background 0.15s;
  }
  .janus-start-btn:hover { background: #15305C; }

  /* ── Locale toggle ────────────────────────────────────── */
  /* Fondo translúcido claro: legible tanto sobre #FAFAFA como
     sobre el header navy del reporte/dashboard. */
  .janus-locale-btn {
    background: rgba(255,255,255,0.85);
    border: 1px solid rgba(55,65,81,0.35);
    border-radius: 3px;
    padding: 0.25rem 0.6rem;
    font-size: 0.72rem;
    font-family: var(--f-mono);
    color: #374151;
    cursor: pointer;
    letter-spacing: 0.06em;
    transition: border-color 0.12s, color 0.12s, background 0.12s;
  }
  .janus-locale-btn:hover { border-color: #374151; background: #FFFFFF; }

  /* ── Inputs ───────────────────────────────────────────── */
  .janus-input {
    width: 100%;
    padding: 0.6rem 0.75rem;
    font-size: 0.9rem;
    border: 1px solid #E5E7EB;
    border-radius: 4px;
    font-family: var(--f-ui);
    color: #111827;
    background: #FFFFFF;
  }

  /* ── Foco visible (teclado) ───────────────────────────── */
  .janus-ctx-btn:focus-visible,
  .janus-act-btn:focus-visible,
  .janus-start-btn:focus-visible,
  .janus-locale-btn:focus-visible,
  .janus-btn:focus-visible,
  .janus-input:focus-visible {
    outline: 2px solid #1B3A6B;
    outline-offset: 2px;
  }

  /* ── Spinner de carga ─────────────────────────────────── */
  .janus-spinner {
    width: 18px;
    height: 18px;
    border: 2px solid #E5E7EB;
    border-top-color: #1B3A6B;
    border-radius: 50%;
    animation: janusSpin 0.7s linear infinite;
  }
  @keyframes janusSpin {
    to { transform: rotate(360deg); }
  }
  @media (prefers-reduced-motion: reduce) {
    /* Sin rotación: el texto que acompaña al spinner ya comunica el estado. */
    .janus-spinner { animation: none; }
  }

  /* ── Animación de entrada ─────────────────────────────── */
  .janus-fade {
    animation: janusFade 0.28s ease;
  }
  @keyframes janusFade {
    from { opacity: 0; transform: translateY(5px); }
    to   { opacity: 1; transform: translateY(0); }
  }
  @media (prefers-reduced-motion: reduce) {
    .janus-fade { animation: none; }
  }
`;
