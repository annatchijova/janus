/**
 * PATCH — App.tsx
 *
 * Agrega routing para el dashboard de HR.
 * URL de acceso: ?assignment=<id>&key=<admin_key>&view=hr
 *
 * El admin_key viaja en la URL solo en dev/demo. En producción,
 * usar una sesión de Clerk o un token de corta duración.
 *
 * Cambios respecto al App.tsx anterior:
 *   1. Importar HRDashboard
 *   2. Leer parámetros "view", "assignment", "key" de la URL
 *   3. Renderizar HRDashboard si view=hr (antes de las fases de simulación)
 */

// AGREGAR este import junto a los otros:
import HRDashboard from "./components/dashboard/HRDashboard";

// REEMPLAZAR la función readParams():
function readParams(): {
  caseId: string | null;
  userId: string | null;
  lang: "es" | "en";
  view: string | null;
  assignmentId: string | null;
  adminKey: string | null;
} {
  const p = new URLSearchParams(window.location.search);
  const lang = p.get("lang");
  return {
    caseId:       p.get("case"),
    userId:       p.get("user"),
    lang:         lang === "en" ? "en" : "es",
    view:         p.get("view"),
    assignmentId: p.get("assignment"),
    adminKey:     p.get("key"),
  };
}

// DENTRO del componente App(), antes del check de !caseId || !userId,
// AGREGAR:

  const { caseId, userId, lang, view, assignmentId, adminKey } = readParams();

  // Dashboard de HR — ruta separada, no requiere caseId/userId
  if (view === "hr" && assignmentId && adminKey) {
    return (
      <>
        <style>{JANUS_STYLES}</style>
        <HRDashboard assignmentId={assignmentId} adminKey={adminKey} />
      </>
    );
  }

// El resto del componente sigue igual.
