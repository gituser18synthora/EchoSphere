/* Intent import / export helpers shared by the Intents tab and its dialogs. */

import {
  downloadIntentImportTemplateCsv, downloadIntentsCsv, exportIntentsPackage, getIntentImportTemplate,
} from "@/services/api";
import type { IntentFileFormat } from "@/types/domain";

/** Key of the phrases that have no assigned language. */
export const UNASSIGNED_LANGUAGE = "und";

/** Route value of a workflow answer intent. */
export const ANSWER_ROUTE = "answer";

/** The backend rejects larger import files. */
export const MAX_IMPORT_FILE_BYTES = 2 * 1024 * 1024;

export type SamplesByLanguage = Record<string, string[]>;

export const normalizePhrase = (s: string) => s.trim().toLowerCase().replace(/\s+/g, " ");

export const totalPhrases = (map: SamplesByLanguage) =>
  Object.values(map).reduce((n, phrases) => n + phrases.length, 0);

/** Languages that have at least one phrase, without the unassigned group. */
export const coveredLanguages = (map: SamplesByLanguage) =>
  Object.keys(map).filter((code) => code !== UNASSIGNED_LANGUAGE && map[code].length > 0);

/** The phrase map of an intent; one saved before languages existed has only `samples`. */
export function phraseMapOf(intent: { samples?: string[]; samplesByLanguage?: SamplesByLanguage } | null): SamplesByLanguage {
  if (!intent) return {};
  if (intent.samplesByLanguage) return intent.samplesByLanguage;
  return intent.samples?.length ? { [UNASSIGNED_LANGUAGE]: intent.samples } : {};
}

/** "26 · 2 languages" for the intents list. */
export function describePhraseCoverage(intent: { samples: string[]; samplesByLanguage?: SamplesByLanguage }): string {
  const languages = coveredLanguages(phraseMapOf(intent)).length;
  if (!languages) return String(intent.samples.length);
  return `${intent.samples.length} · ${languages} ${languages === 1 ? "language" : "languages"}`;
}

/** JSON or CSV, from the file name; falls back to how the text starts. */
export function detectImportFormat(fileName: string, content: string): IntentFileFormat {
  const lower = fileName.toLowerCase();
  if (lower.endsWith(".csv")) return "csv";
  if (lower.endsWith(".json")) return "json";
  return /^\s*[[{]/.test(content.replace(/^\ufeff/, "")) ? "json" : "csv";
}

function saveJsonFile(filename: string, data: unknown): string {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  // Revoking synchronously can cancel a download in some browsers.
  window.setTimeout(() => URL.revokeObjectURL(url), 1_000);
  return filename;
}

/** Download the bot's intents (or only `ids`). Resolves to the saved file name. */
export async function downloadIntents(botId: string, format: IntentFileFormat, ids?: string[]): Promise<string> {
  if (format === "csv") return downloadIntentsCsv(botId, ids);
  return saveJsonFile(`intents_${botId}.json`, await exportIntentsPackage(botId, ids));
}

export async function downloadIntentTemplate(botId: string, format: IntentFileFormat): Promise<string> {
  if (format === "csv") return downloadIntentImportTemplateCsv(botId);
  return saveJsonFile("intents_import_template.json", await getIntentImportTemplate(botId));
}
