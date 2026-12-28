/* Import intents from a JSON or CSV file.

   Choosing a file runs a dry run on the server: every intent of the file is
   listed with what the import would do (create / update / skip / error) and
   why. Nothing is written until Import is pressed; intents with errors are
   left out and reported, they never block the others. */

import { useRef, useState } from "react";
import { importIntents, previewIntentImport } from "@/services/api";
import type {
  IntentDuplicateMode, IntentFileFormat, IntentImportAction, IntentImportPreview,
  IntentImportPreviewItem, IntentImportResult, IntentImportResultRow,
} from "@/types/domain";
import { Button, Callout, Modal } from "@/components/ui";
import { Icon } from "@/components/Icon";
import {
  MAX_IMPORT_FILE_BYTES, UNASSIGNED_LANGUAGE, detectImportFormat, downloadIntentTemplate,
} from "./intentTransfer";

const ACTION_CHIP: Record<IntentImportAction, { label: string; className: string }> = {
  create: { label: "Create", className: "chip-good" },
  update: { label: "Update", className: "chip-info" },
  skip: { label: "Skip", className: "chip-neutral" },
  error: { label: "Error", className: "chip-critical" },
};

const errMsg = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback);

const languageLabel = (code: string) => (code === UNASSIGNED_LANGUAGE ? "unassigned" : code);

function phraseSummary(item: IntentImportPreviewItem): string {
  const parts = Object.entries(item.phrasesByLanguage).map(([code, n]) => `${languageLabel(code)} ${n}`);
  return parts.length ? parts.join(" · ") : "—";
}

function ResultRows({ title, rows }: { title: string; rows: IntentImportResultRow[] }) {
  if (!rows.length) return null;
  return (
    <div className="mt-12">
      <span className="t-label">{title}</span>
      <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: 12.5 }}>
        {rows.map((row) => (
          <li key={`${row.index}-${row.name}`}>
            <code>{row.name || row.code || `Entry ${row.index}`}</code>
            {row.line != null && <span className="t-micro"> (line {row.line})</span>}
            {row.reason && <> — {row.reason}</>}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function IntentImportDialog({ botId, open, canManage, permTitle, onClose, onImported }: {
  botId: string;
  open: boolean;
  canManage: boolean;
  permTitle?: string;
  onClose: () => void;
  /** Called after an import that wrote something, so the list can refresh. */
  onImported: (result: IntentImportResult) => void;
}) {
  const fileRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<{ name: string; format: IntentFileFormat; content: string } | null>(null);
  const [duplicates, setDuplicates] = useState<IntentDuplicateMode>("skip");
  const [preview, setPreview] = useState<IntentImportPreview | null>(null);
  const [result, setResult] = useState<IntentImportResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [templateError, setTemplateError] = useState<string | null>(null);

  const reset = () => {
    setFile(null);
    setPreview(null);
    setResult(null);
    setError(null);
    setTemplateError(null);
    setDuplicates("skip");
  };

  const close = () => {
    if (busy) return;
    reset();
    onClose();
  };

  const runPreview = async (next: { name: string; format: IntentFileFormat; content: string }, mode: IntentDuplicateMode) => {
    setChecking(true);
    setError(null);
    try {
      setPreview(await previewIntentImport(botId, { format: next.format, content: next.content, duplicates: mode }));
    } catch (e) {
      setPreview(null);
      setError(errMsg(e, "Could not read that file."));
    } finally {
      setChecking(false);
    }
  };

  const onFile: React.ChangeEventHandler<HTMLInputElement> = async (ev) => {
    const chosen = ev.target.files?.[0];
    ev.target.value = "";
    if (!chosen) return;
    setResult(null);
    setPreview(null);
    setError(null);
    if (chosen.size > MAX_IMPORT_FILE_BYTES) {
      setFile(null);
      setError(`“${chosen.name}” is larger than 2 MB. Split it into smaller files.`);
      return;
    }
    let content: string;
    try {
      content = await chosen.text();
    } catch {
      setFile(null);
      setError(`“${chosen.name}” could not be read.`);
      return;
    }
    const next = { name: chosen.name, format: detectImportFormat(chosen.name, content), content };
    setFile(next);
    await runPreview(next, duplicates);
  };

  const changeDuplicates = (mode: IntentDuplicateMode) => {
    if (mode === duplicates || checking || busy) return;
    setDuplicates(mode);
    if (file) void runPreview(file, mode);
  };

  const importNow = async () => {
    if (!file || !preview) return;
    setBusy(true);
    setError(null);
    try {
      const done = await importIntents(botId, { format: file.format, content: file.content, duplicates });
      setResult(done);
      if (done.totals.created + done.totals.updated > 0) onImported(done);
    } catch (e) {
      setError(errMsg(e, "Import failed."));
    } finally {
      setBusy(false);
    }
  };

  const template = async (format: IntentFileFormat) => {
    setTemplateError(null);
    try {
      await downloadIntentTemplate(botId, format);
    } catch (e) {
      setTemplateError(errMsg(e, "Could not download the template."));
    }
  };

  const writable = preview ? preview.totals.create + preview.totals.update : 0;

  return (
    <Modal
      open={open}
      onClose={close}
      wide
      title="Import intents"
      sub="Add or update intents in bulk from a JSON or CSV file. Check the preview before anything is written."
      footer={result ? (
        <Button variant="primary" onClick={close}>Done</Button>
      ) : (
        <>
          <Button variant="ghost" onClick={close} disabled={busy}>Cancel</Button>
          <Button
            variant="primary" icon="upload" busy={busy}
            disabled={!canManage || !preview || checking || writable === 0}
            title={permTitle}
            onClick={importNow}
          >
            {writable > 0 ? `Import ${writable} ${writable === 1 ? "intent" : "intents"}` : "Import"}
          </Button>
        </>
      )}
    >
      {result ? (
        <>
          <Callout
            tone={result.totals.failed ? "warning" : "good"}
            title={result.totals.created + result.totals.updated > 0 ? "Import finished" : "Nothing was imported"}
          >
            <div className="mt-4" aria-label="Import result">
              {result.totals.created} created · {result.totals.updated} updated ·{" "}
              {result.totals.skipped} skipped · {result.totals.failed} failed
            </div>
            {result.totals.failed > 0 && (
              <div className="mt-4">Intents with errors were not written. The others were imported.</div>
            )}
          </Callout>
          <ResultRows title="Failed" rows={result.failed} />
          <ResultRows title="Skipped" rows={result.skipped} />
          <ResultRows title="Created" rows={result.created} />
          <ResultRows title="Updated" rows={result.updated} />
        </>
      ) : (
        <>
          <div className="dropzone" role="group" aria-label="Intents file">
            <span className="dropzone-icon"><Icon name="upload" size={20} /></span>
            <span className="t-strong" style={{ fontSize: 13 }}>
              {file?.name ?? "Select a JSON export or a CSV with one row per training phrase"}
            </span>
            <Button icon="file" disabled={busy || checking} onClick={() => fileRef.current?.click()}>
              {file ? "Choose another file" : "Choose JSON or CSV file"}
            </Button>
            <input
              ref={fileRef}
              type="file"
              accept=".json,.csv,application/json,text/csv"
              style={{ display: "none" }}
              aria-label="Choose intents file"
              onChange={onFile}
            />
            <div className="row gap-6 wrap" style={{ justifyContent: "center" }}>
              <span className="t-micro">Start from a template:</span>
              <Button variant="ghost" size="sm" icon="download" onClick={() => template("json")}>JSON template</Button>
              <Button variant="ghost" size="sm" icon="download" onClick={() => template("csv")}>CSV template</Button>
            </div>
          </div>

          {templateError && (
            <div className="mt-12"><Callout tone="critical" title="Template download failed">{templateError}</Callout></div>
          )}
          {error && (
            <div className="mt-12"><Callout tone="critical" title="This file cannot be imported">{error}</Callout></div>
          )}
          {checking && <div className="t-sub mt-12" role="status">Checking the file…</div>}

          {preview && (
            <div className="col gap-12 mt-12">
              <div className="row-between gap-8 wrap">
                <div className="row gap-6 wrap" aria-label="Preview totals">
                  <span className="chip chip-good">{preview.totals.create} to create</span>
                  <span className="chip chip-info">{preview.totals.update} to update</span>
                  <span className="chip chip-neutral">{preview.totals.skip} to skip</span>
                  <span className={`chip ${preview.totals.error ? "chip-critical" : "chip-neutral"}`}>
                    {preview.totals.error} with errors
                  </span>
                  <span className="t-micro">{preview.totals.phrases} phrases</span>
                </div>
                <div className="row gap-8">
                  <span className="t-micro">When an intent already exists</span>
                  <div className="segmented" role="group" aria-label="When an intent already exists">
                    <button type="button" aria-pressed={duplicates === "skip"} onClick={() => changeDuplicates("skip")}>Skip</button>
                    <button type="button" aria-pressed={duplicates === "update"} onClick={() => changeDuplicates("update")}>Update</button>
                  </div>
                </div>
              </div>

              {duplicates === "update" && preview.totals.update > 0 && (
                <Callout tone="warning">
                  Update replaces the settings and training phrases the file lists for each existing intent.
                  The intent’s code never changes.
                </Callout>
              )}
              {preview.fileWarnings.length > 0 && (
                <Callout tone="warning" title="File warnings">
                  <ul style={{ margin: 0, paddingLeft: 18 }}>
                    {preview.fileWarnings.map((w) => <li key={w}>{w}</li>)}
                  </ul>
                </Callout>
              )}

              <div className="table-wrap" style={{ border: "1px solid var(--hairline)", borderRadius: 10, maxHeight: 340, overflowY: "auto" }}>
                <table className="table" aria-label="Import preview">
                  <thead>
                    <tr><th>Intent</th><th>Phrases</th><th>Action</th><th>Details</th></tr>
                  </thead>
                  <tbody>
                    {preview.items.map((item) => (
                      <tr key={item.index}>
                        <td>
                          <code className="t-strong" style={{ fontSize: 12.5 }}>{item.name || item.code || `Entry ${item.index}`}</code>
                          <div className="t-micro">
                            {item.code}{item.line != null ? `${item.code ? " · " : ""}line ${item.line}` : ""}
                          </div>
                        </td>
                        <td>
                          <span className="t-num">{item.phraseCount}</span>
                          <div className="t-micro">{phraseSummary(item)}</div>
                        </td>
                        <td><span className={`chip ${ACTION_CHIP[item.action].className}`}>{ACTION_CHIP[item.action].label}</span></td>
                        <td style={{ fontSize: 12.5 }}>
                          {item.reason && <div className="t-sub">{item.reason}</div>}
                          {item.errors.map((issue, i) => (
                            <div key={`e${i}`} className="t-bad row gap-4"><Icon name="alert" size={12} />{issue.message}</div>
                          ))}
                          {item.warnings.map((issue, i) => (
                            <div key={`w${i}`} className="t-sub">{issue.message}</div>
                          ))}
                          {!item.reason && !item.errors.length && !item.warnings.length && <span className="t-micro">—</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {preview.items.length === 0 && <span className="t-micro">The file has no intents.</span>}
              {writable === 0 && preview.items.length > 0 && (
                <span className="t-micro">Nothing to write: every intent is skipped or has errors.</span>
              )}
            </div>
          )}
        </>
      )}
    </Modal>
  );
}
