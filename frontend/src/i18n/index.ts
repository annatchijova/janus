/**
 * Minimal i18n hook — reads from static JSON files.
 *
 * Usage:
 *   const { t, locale, setLocale } = useI18n();
 *   t("simulation.title")  → "Simulación" | "Simulation"
 */

import es from "./es.json";
import en from "./en.json";

type Locale = "es" | "en";

type DeepRecord = {
  [key: string]: string | DeepRecord;
};

const TRANSLATIONS: Record<Locale, DeepRecord> = { es, en };

// Resolve a dotted key like "simulation.title" into the nested dict.
function resolve(dict: DeepRecord, key: string): string {
  const parts = key.split(".");
  let node: string | DeepRecord = dict;
  for (const part of parts) {
    if (typeof node !== "object" || !(part in node)) {
      return key; // fallback: return the key itself
    }
    node = node[part];
  }
  return typeof node === "string" ? node : key;
}

// Interpolate {{variable}} placeholders.
function interpolate(template: string, vars: Record<string, string>): string {
  return template.replace(/\{\{(\w+)\}\}/g, (_, k) => vars[k] ?? `{{${k}}}`);
}

// ---------------------------------------------------------------------------
// Module-level locale state (simple singleton — no React context needed
// for this scale; lift to context if multi-component sync is required).
// ---------------------------------------------------------------------------

let _locale: Locale = "es";
const _listeners = new Set<() => void>();

export function getLocale(): Locale {
  return _locale;
}

export function setLocale(l: Locale): void {
  _locale = l;
  // Mantener el lang del documento en sincronía (lectores de pantalla,
  // selección de diccionario del navegador).
  document.documentElement.lang = l;
  _listeners.forEach((cb) => cb());
}

export function t(
  key: string,
  vars?: Record<string, string>,
): string {
  const raw = resolve(TRANSLATIONS[_locale], key);
  return vars ? interpolate(raw, vars) : raw;
}

// React hook — re-renders on locale change.
import { useState, useEffect } from "react";

export function useI18n() {
  const [, forceUpdate] = useState(0);

  useEffect(() => {
    const cb = () => forceUpdate((n) => n + 1);
    _listeners.add(cb);
    return () => { _listeners.delete(cb); };
  }, []);

  return {
    locale: _locale,
    setLocale,
    t,
  };
}
