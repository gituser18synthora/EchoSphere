/* Training phrases of one intent, grouped by language.

   One tab per bot language (plus any other language that already has
   phrases) and "Unassigned" while phrases without a language remain. A
   phrase may exist once per intent, whichever language it is under. */

import { useMemo, useState } from "react";
import { Button } from "@/components/ui";
import { Icon } from "@/components/Icon";
import {
  UNASSIGNED_LANGUAGE, normalizePhrase, totalPhrases, type SamplesByLanguage,
} from "./intentTransfer";

export interface PhraseLanguage { code: string; name: string }

export function IntentPhrasesEditor({ value, onChange, languages, onLanguageUsed }: {
  value: SamplesByLanguage;
  onChange: (next: SamplesByLanguage) => void;
  /** The bot's languages, in display order. */
  languages: PhraseLanguage[];
  /** A phrase was put under this language (so the intent can list it). */
  onLanguageUsed?: (code: string) => void;
}) {
  const unassigned = value[UNASSIGNED_LANGUAGE] ?? [];
  const tabs = useMemo(() => {
    const known = new Set(languages.map((l) => l.code));
    const extra = Object.keys(value)
      .filter((code) => code !== UNASSIGNED_LANGUAGE && !known.has(code) && value[code].length > 0)
      .map((code) => ({ code, name: code }));
    return [...languages, ...extra];
  }, [languages, value]);

  const [active, setActive] = useState(() => {
    const firstWithPhrases = tabs.find((l) => (value[l.code] ?? []).length > 0);
    if (firstWithPhrases) return firstWithPhrases.code;
    return unassigned.length || !tabs.length ? UNASSIGNED_LANGUAGE : tabs[0].code;
  });
  const [input, setInput] = useState("");
  const [error, setError] = useState<string | null>(null);

  const showUnassigned = unassigned.length > 0 || active === UNASSIGNED_LANGUAGE;
  const phrases = value[active] ?? [];
  const labelOf = (code: string) => {
    if (code === UNASSIGNED_LANGUAGE) return "Unassigned";
    const language = tabs.find((l) => l.code === code);
    return language && language.name !== code ? `${language.name} (${code})` : code;
  };

  const languageOf = (phrase: string): string | null => {
    const norm = normalizePhrase(phrase);
    for (const [code, list] of Object.entries(value)) {
      if (list.some((p) => normalizePhrase(p) === norm)) return code;
    }
    return null;
  };

  const add = () => {
    const phrase = input.trim();
    if (!phrase) return;
    const owner = languageOf(phrase);
    if (owner) {
      setError(owner === active
        ? "That training phrase is already in the list."
        : `That training phrase is already listed under ${labelOf(owner)}.`);
      return;
    }
    onChange({ ...value, [active]: [...phrases, phrase] });
    if (active !== UNASSIGNED_LANGUAGE) onLanguageUsed?.(active);
    setInput("");
    setError(null);
  };

  const remove = (index: number) =>
    onChange({ ...value, [active]: phrases.filter((_, i) => i !== index) });

  const moveUnassigned = (indexes: number[], target: string) => {
    if (!target || !indexes.length) return;
    const moving = unassigned.filter((_, i) => indexes.includes(i));
    onChange({
      ...value,
      [UNASSIGNED_LANGUAGE]: unassigned.filter((_, i) => !indexes.includes(i)),
      [target]: [...(value[target] ?? []), ...moving],
    });
    onLanguageUsed?.(target);
  };

  const count = totalPhrases(value);

  return (
    <div>
      <span className="t-label">Training phrases ({count})</span>
      <div className="row gap-6 wrap mt-8" role="tablist" aria-label="Training phrase languages">
        {[...tabs, ...(showUnassigned ? [{ code: UNASSIGNED_LANGUAGE, name: "Unassigned" }] : [])].map((l) => {
          const on = l.code === active;
          return (
            <button
              key={l.code} type="button" role="tab" aria-selected={on}
              className={`chip ${on ? "chip-brand" : "chip-neutral"}`}
              style={{ cursor: "pointer", border: 0 }}
              onClick={() => { setActive(l.code); setError(null); }}
            >
              {labelOf(l.code)} · {(value[l.code] ?? []).length}
            </button>
          );
        })}
      </div>

      <div className="col gap-6 mt-8" role="tabpanel" aria-label={`${labelOf(active)} training phrases`}>
        {active === UNASSIGNED_LANGUAGE && unassigned.length > 0 && tabs.length > 0 && (
          <div className="row-between gap-8">
            <span className="t-micro">These phrases have no language yet. Move each one to the language it is spoken in.</span>
            <select
              className="select" style={{ width: 190 }} value="" aria-label="Move all unassigned phrases to"
              onChange={(e) => moveUnassigned(unassigned.map((_, i) => i), e.target.value)}
            >
              <option value="">Move all to…</option>
              {tabs.map((l) => <option key={l.code} value={l.code}>{labelOf(l.code)}</option>)}
            </select>
          </div>
        )}
        {phrases.length === 0 && (
          <span className="t-micro">
            {active === UNASSIGNED_LANGUAGE ? "No unassigned phrases." : `No ${labelOf(active)} phrases yet.`}
          </span>
        )}
        {phrases.map((phrase, i) => (
          <div key={`${phrase}-${i}`} className="row-between gap-8 card-pad-sm" style={{ background: "var(--surface-2)", borderRadius: 8, fontSize: 12.5 }}>
            <span className="grow">“{phrase}”</span>
            {active === UNASSIGNED_LANGUAGE && tabs.length > 0 && (
              <select
                className="select" style={{ width: 150, height: 26, fontSize: 12 }} value=""
                aria-label={`Move ${phrase} to`}
                onChange={(e) => moveUnassigned([i], e.target.value)}
              >
                <option value="">Move to…</option>
                {tabs.map((l) => <option key={l.code} value={l.code}>{labelOf(l.code)}</option>)}
              </select>
            )}
            <button type="button" className="btn-icon" style={{ width: 24, height: 24 }} aria-label={`Remove sample ${phrase}`} onClick={() => remove(i)}>
              <Icon name="x" size={12} />
            </button>
          </div>
        ))}
        <div className="row gap-8">
          <input
            className="input grow" value={input} aria-label="Add training phrase" aria-invalid={error ? true : undefined}
            placeholder={active === UNASSIGNED_LANGUAGE
              ? "Add a phrase without a language, then press Enter…"
              : `Add a ${labelOf(active)} phrase, then press Enter…`}
            onChange={(e) => { setInput(e.target.value); if (error) setError(null); }}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }}
          />
          <Button size="sm" icon="plus" onClick={add}>Add</Button>
        </div>
        {error && <span className="field-error"><Icon name="alert" size={12} />{error}</span>}
      </div>
    </div>
  );
}
