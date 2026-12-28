"""Intent training phrases by language, and intent import / export.

Everything here is plain data in, plain data out: no HTTP and no database
session. ``backend/routers/intents.py`` loads the rows and the reference
catalog, and writes the plan this module produces.

Training phrases
    ``Intent.samples_by_language`` is ``{"<language code>": ["phrase", ...]}``;
    the key ``und`` holds phrases with no assigned language. ``Intent.samples``
    stays the flat list the runtime reads and is always the de-duplicated
    union of the map. The column ships before its migration runs everywhere,
    so every reader and writer goes through the helpers below: on a database
    without the column a row reads as ``{"und": samples}`` and only
    ``samples`` is written.

Import / export
    JSON (``echosphere.intents`` package) and CSV (one row per phrase, made
    for a spreadsheet). References to workflows, API connections and
    knowledge bases travel as ``{id, name}`` and are resolved again inside the
    target bot's tenant; an intent's own id never travels.
"""

from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone

UNASSIGNED_LANGUAGE = "und"
SAMPLES_COLUMN = "samples_by_language"
LANGUAGE_CODE_MAX = 15

FORMAT_ID = "echosphere.intents"
FORMAT_VERSION = 1
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_INTENTS = 2000
MAX_PHRASES = 50000

ANSWER_ROUTE = "answer"
FALLBACK_BEHAVIORS = ("clarify", "handoff", "llm")
STATUSES = ("active", "needs_samples", "disabled", "archived")

CSV_COLUMNS = (
    "code", "name", "category", "description", "language", "sample",
    "confidence_threshold", "route", "workflow", "api_connection",
    "knowledge_bases", "entities", "optional_entities", "priority",
    "fallback_behavior", "handoff_enabled", "status", "languages",
)
CSV_LIST_SEPARATOR = "|"
_CSV_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


# ── training phrases by language ─────────────────────────────────────────────


class SamplesError(ValueError):
    """Training phrases that cannot be stored; ``phrase`` names a duplicate."""

    def __init__(self, message: str, phrase: str | None = None):
        super().__init__(message)
        self.message = message
        self.phrase = phrase


def normalize_phrase(phrase: str) -> str:
    return re.sub(r"\s+", " ", phrase.strip().lower())


def _language_key(key) -> str:
    if not isinstance(key, str) or not key.strip():
        raise SamplesError("Every group of training phrases needs a language code.")
    code = key.strip()
    if code.lower() == UNASSIGNED_LANGUAGE:
        return UNASSIGNED_LANGUAGE
    if len(code) > LANGUAGE_CODE_MAX:
        raise SamplesError(
            f"Language code '{code[:30]}' is longer than {LANGUAGE_CODE_MAX} characters."
        )
    return code


def clean_samples_by_language(raw) -> dict[str, list[str]]:
    """Validated map: phrases stripped, empties and empty languages dropped.
    A phrase may appear once per intent, across all languages."""
    if not isinstance(raw, dict):
        raise SamplesError(
            'Training phrases must be grouped by language: {"<language code>": ["phrase", ...]}.'
        )
    cleaned: dict[str, list[str]] = {}
    seen: set[str] = set()
    for key, phrases in raw.items():
        language = _language_key(key)
        if not isinstance(phrases, (list, tuple)):
            raise SamplesError(f"Training phrases for '{language}' must be a list.")
        bucket = cleaned.setdefault(language, [])
        for phrase in phrases:
            if not isinstance(phrase, str):
                raise SamplesError(f"Training phrases for '{language}' must be text.")
            phrase = phrase.strip()
            if not phrase:
                continue
            norm = normalize_phrase(phrase)
            if norm in seen:
                raise SamplesError(
                    f"Duplicate training phrase: '{phrase}'. Each phrase must be unique.",
                    phrase=phrase,
                )
            seen.add(norm)
            bucket.append(phrase)
    return {language: phrases for language, phrases in cleaned.items() if phrases}


def flatten_samples(by_language: dict | None) -> list[str]:
    """The flat ``samples`` list of a map: languages in the order given,
    phrases in order, each phrase once."""
    flat: list[str] = []
    seen: set[str] = set()
    for phrases in (by_language or {}).values():
        for phrase in phrases or []:
            if not isinstance(phrase, str):
                continue
            norm = normalize_phrase(phrase)
            if norm and norm not in seen:
                seen.add(norm)
                flat.append(phrase)
    return flat


def reconcile_samples_by_language(by_language: dict | None, samples: list | None) -> dict[str, list[str]]:
    """The map that matches a flat list: every phrase of ``samples`` under the
    language the map knows it by, or under ``und`` when it is new; phrases the
    list no longer has are gone. Languages come in the order their first
    phrase has in ``samples``, which is how the order survives a JSON column
    that does not keep the order of its keys."""
    language_of: dict[str, str] = {}
    if isinstance(by_language, dict):
        for language, phrases in by_language.items():
            for phrase in phrases or []:
                if isinstance(phrase, str):
                    language_of.setdefault(normalize_phrase(phrase), language)
    result: dict[str, list[str]] = {}
    seen: set[str] = set()
    for phrase in samples or []:
        if not isinstance(phrase, str) or not phrase.strip():
            continue
        norm = normalize_phrase(phrase)
        if norm in seen:
            continue
        seen.add(norm)
        result.setdefault(language_of.get(norm, UNASSIGNED_LANGUAGE), []).append(phrase)
    return result


def sample_languages(by_language: dict | None) -> list[str]:
    return [
        language for language, phrases in (by_language or {}).items()
        if language != UNASSIGNED_LANGUAGE and phrases
    ]


def merge_languages(existing: list | None, by_language: dict | None) -> list[str]:
    """An intent's language list once its phrases cover ``by_language``."""
    merged = [code for code in (existing or []) if isinstance(code, str)]
    for language in sample_languages(by_language):
        if language not in merged:
            merged.append(language)
    return merged


def samples_by_language_available() -> bool:
    """False on a database where migration b6e8d0f2a4c7 has not run yet."""
    from shared.db import schema_features

    return schema_features.column_exists("intents", SAMPLES_COLUMN)


def unavailable_columns(model) -> set[str]:
    """Columns of ``model`` a row copier must neither read nor write on this
    database (reading a deferred column that is not there fails)."""
    if getattr(model, "__tablename__", None) == "intents" and not samples_by_language_available():
        return {SAMPLES_COLUMN}
    return set()


def intent_load_options() -> list:
    """Query options that load the phrase map with the row, when it exists."""
    if not samples_by_language_available():
        return []
    from sqlalchemy.orm import undefer

    from shared.models import Intent

    return [undefer(Intent.samples_by_language)]


def _legacy_map(samples: list) -> dict[str, list[str]]:
    return {UNASSIGNED_LANGUAGE: list(samples)} if samples else {}


def read_samples_by_language(intent) -> dict[str, list[str]]:
    """The phrase map of a row. Rows written before the column existed, and
    every row on a database without it, read as ``{"und": samples}``.
    ``samples`` decides which phrases exist and in which order the languages
    come; the stored map only says which language a phrase belongs to, so a
    map that drifted from ``samples`` still reads right. Nothing is written."""
    samples = list(intent.samples or [])
    if not samples_by_language_available():
        return _legacy_map(samples)
    stored = intent.samples_by_language
    if not isinstance(stored, dict):
        return _legacy_map(samples)
    return reconcile_samples_by_language(stored, samples)


def stored_samples_by_language(intent) -> dict | None:
    """The raw column, or None when the row or this database has none."""
    if not samples_by_language_available():
        return None
    stored = intent.samples_by_language
    return stored if isinstance(stored, dict) else None


def sample_columns(samples: list[str], by_language: dict | None) -> dict:
    """Column values for a row's phrases. ``by_language=None`` keeps the
    legacy shape (flat list only)."""
    columns: dict = {"samples": samples}
    if by_language is not None and samples_by_language_available():
        columns[SAMPLES_COLUMN] = by_language
    return columns


def write_samples(intent, samples: list[str], by_language: dict | None) -> None:
    for column, value in sample_columns(samples, by_language).items():
        setattr(intent, column, value)


def align_transfer_values(model, values: dict) -> dict:
    """Bot/tenant package values for one row, safe to write here: the phrase
    map is dropped where the column is missing, and otherwise follows the
    package's ``samples`` (a package from an older build carries no map)."""
    if getattr(model, "__tablename__", None) != "intents":
        return values
    if not samples_by_language_available():
        values.pop(SAMPLES_COLUMN, None)
        return values
    if "samples" in values:
        stored = values.get(SAMPLES_COLUMN)
        samples = list(values["samples"] or [])
        if not isinstance(stored, dict):
            values[SAMPLES_COLUMN] = None
        else:
            values[SAMPLES_COLUMN] = reconcile_samples_by_language(stored, samples)
            values["samples"] = flatten_samples(values[SAMPLES_COLUMN])
    return values


# ── reference catalog ────────────────────────────────────────────────────────


@dataclass
class ReferenceCatalog:
    """What an intent of the target bot may reference: every live workflow,
    API connection and knowledge base of the bot's tenant (plus global
    knowledge), the tenant's entity names and the platform's language codes."""

    bot_id: str
    workflows: list[dict] = field(default_factory=list)        # {id, name, botId}
    api_connections: list[dict] = field(default_factory=list)  # {id, name, botId}
    knowledge_bases: list[dict] = field(default_factory=list)  # {id, name, botId, scope}
    entity_names: set[str] = field(default_factory=set)
    language_codes: set[str] = field(default_factory=set)

    def own_workflow(self, item: dict) -> bool:
        return item.get("botId") == self.bot_id

    def own_api_connection(self, item: dict) -> bool:
        return item.get("botId") in (None, self.bot_id)

    def own_knowledge_base(self, item: dict) -> bool:
        return item.get("botId") in (None, self.bot_id)


def slugify_workflow_name(name: str) -> str:
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", (name or "").lower())).strip("_")


def _named(items: list[dict], is_own, name: str) -> list[dict]:
    target = (name or "").strip()
    if not target:
        return []
    return [item for item in items if is_own(item) and (item.get("name") or "").strip() == target]


def _ref_label(ref: dict) -> str:
    return str(ref.get("name") or ref.get("id") or "")


def _resolve_reference(ref: dict, items: list[dict], is_own, kind: str) -> tuple[str | None, str | None, str | None]:
    """``(id, error, warning)`` for one ``{id, name}`` reference: by id inside
    the tenant, then by exact name among what the target bot owns or shares."""
    found = next((item for item in items if ref.get("id") and item["id"] == ref["id"]), None)
    if found is not None:
        if is_own(found):
            return found["id"], None, None
        name = (ref.get("name") or found.get("name") or "").strip()
        twins = _named(items, is_own, name)
        if len(twins) == 1:
            return twins[0]["id"], None, (
                f"{kind.capitalize()} '{name}' belongs to another bot; this bot's "
                f"{kind} with the same name is used instead."
            )
        return found["id"], None, (
            f"{kind.capitalize()} '{name or found['id']}' belongs to another bot of this "
            "workspace. The reference is kept, but calls on this bot may not find it."
        )
    for candidate in dict.fromkeys(filter(None, (ref.get("name"), ref.get("id")))):
        matches = _named(items, is_own, candidate)
        if len(matches) == 1:
            return matches[0]["id"], None, None
        if len(matches) > 1:
            return None, (
                f"{kind.capitalize()} name '{candidate}' is ambiguous: {len(matches)} "
                f"{kind}s of this bot have it. Reference it by id."
            ), None
    return None, f"{kind.capitalize()} '{_ref_label(ref)}' was not found in this workspace.", None


# ── export ───────────────────────────────────────────────────────────────────


def _lookup_ref(ref_id: str | None, items: list[dict]) -> dict | None:
    if not ref_id:
        return None
    found = next((item for item in items if item["id"] == ref_id), None)
    return {"id": ref_id, "name": found.get("name") if found else None}


def export_entry(intent: dict, catalog: ReferenceCatalog) -> dict:
    """One intent in package shape, from its API form (``serialize_intent``)."""
    route = intent.get("route") or ""
    route_workflow = None
    if route.startswith("workflow:"):
        route_ref = route.split(":", 1)[1]
        if any(item["id"] == route_ref for item in catalog.workflows):
            route_workflow = _lookup_ref(route_ref, catalog.workflows)
    by_language = intent.get("samplesByLanguage")
    if not isinstance(by_language, dict):
        by_language = _legacy_map(list(intent.get("samples") or []))
    return {
        "code": intent.get("code") or "",
        "name": intent.get("name") or "",
        "category": intent.get("category") or "",
        "description": intent.get("description") or "",
        "samplesByLanguage": {language: list(phrases) for language, phrases in by_language.items()},
        "languages": list(intent.get("languages") or []),
        "confidenceThreshold": intent.get("confidenceThreshold", 0.7),
        "route": route,
        "workflow": _lookup_ref(intent.get("workflowId"), catalog.workflows),
        "routeWorkflow": route_workflow,
        "apiConnection": _lookup_ref(intent.get("apiConnectionId"), catalog.api_connections),
        "knowledgeBases": [
            _lookup_ref(kb_id, catalog.knowledge_bases) for kb_id in intent.get("kbIds") or []
        ],
        "entities": list(intent.get("entities") or []),
        "optionalEntities": list(intent.get("optionalEntities") or []),
        "priority": intent.get("priority", 100),
        "fallbackBehavior": intent.get("fallbackBehavior") or "",
        "handoffEnabled": bool(intent.get("handoffEnabled")),
        "status": intent.get("status") or "active",
    }


def build_package(bot_id: str, bot_name: str, entries: list[dict],
                  exported_at: datetime | None = None) -> dict:
    stamp = (exported_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return {
        "format": FORMAT_ID,
        "version": FORMAT_VERSION,
        "exportedAt": stamp.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "bot": {"id": bot_id, "name": bot_name},
        "intents": entries,
    }


def _guard_cell(value: str) -> str:
    """Spreadsheets run a cell that starts like a formula. Such a cell (and
    one that already starts with an apostrophe, so reading stays exact) gets
    a leading apostrophe; :func:`_unguard_cell` takes it off again."""
    if value.startswith(("'",) + _CSV_FORMULA_STARTS):
        return "'" + value
    return value


def _unguard_cell(value: str) -> str:
    if len(value) > 1 and value[0] == "'" and value[1] in ("'",) + _CSV_FORMULA_STARTS:
        return value[1:]
    return value


def _reference_cell(ref: dict | None, items: list[dict], is_own) -> str:
    """The name when it identifies exactly this record for the bot (easier to
    read and to re-point in a spreadsheet), otherwise the id."""
    if not ref:
        return ""
    name = ref.get("name") or ""
    if name and name == name.strip() and CSV_LIST_SEPARATOR not in name:
        matches = _named(items, is_own, name)
        if (len(matches) == 1 and matches[0]["id"] == ref.get("id")
                and not any(item["id"] == name for item in items)):
            return name
    return str(ref.get("id") or name)


def _number_cell(value) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return repr(value) if isinstance(value, float) else str(value)


def to_csv(entries: list[dict], catalog: ReferenceCatalog | None = None) -> str:
    """Spreadsheet form of package entries: one row per phrase. The first row
    of an intent carries its settings; an intent without phrases is one row."""
    catalog = catalog or ReferenceCatalog(bot_id="")
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    for entry in entries:
        settings = {
            "category": entry.get("category") or "",
            "description": entry.get("description") or "",
            "confidence_threshold": _number_cell(entry.get("confidenceThreshold", 0.7)),
            "route": entry.get("route") or "",
            "workflow": _reference_cell(entry.get("workflow"), catalog.workflows, catalog.own_workflow),
            "api_connection": _reference_cell(
                entry.get("apiConnection"), catalog.api_connections, catalog.own_api_connection),
            "knowledge_bases": CSV_LIST_SEPARATOR.join(
                _reference_cell(ref, catalog.knowledge_bases, catalog.own_knowledge_base)
                for ref in entry.get("knowledgeBases") or [] if ref
            ),
            "entities": CSV_LIST_SEPARATOR.join(entry.get("entities") or []),
            "optional_entities": CSV_LIST_SEPARATOR.join(entry.get("optionalEntities") or []),
            "priority": _number_cell(entry.get("priority", 100)),
            "fallback_behavior": entry.get("fallbackBehavior") or "",
            "handoff_enabled": "true" if entry.get("handoffEnabled") else "false",
            "status": entry.get("status") or "",
            "languages": CSV_LIST_SEPARATOR.join(entry.get("languages") or []),
        }
        phrases = [
            (language, phrase)
            for language, items in (entry.get("samplesByLanguage") or {}).items()
            for phrase in items
        ] or [("", "")]
        for position, (language, phrase) in enumerate(phrases):
            row = {"code": entry.get("code") or "", "name": entry.get("name") or "",
                   "language": language, "sample": phrase}
            if position == 0:
                row.update(settings)
            writer.writerow([_guard_cell(str(row.get(column, ""))) for column in CSV_COLUMNS])
    return out.getvalue()


def template_entries() -> list[dict]:
    """Example intents for the downloadable import template. They reference
    nothing, so the template itself imports cleanly into any bot."""

    def entry(code, name, category, description, route, by_language, **extra) -> dict:
        base = {
            "code": code, "name": name, "category": category, "description": description,
            "samplesByLanguage": by_language, "languages": sample_languages(by_language),
            "confidenceThreshold": 0.7, "route": route, "workflow": None,
            "routeWorkflow": None, "apiConnection": None, "knowledgeBases": [],
            "entities": [], "optionalEntities": [], "priority": 100,
            "fallbackBehavior": "clarify", "handoffEnabled": False, "status": "active",
        }
        base.update(extra)
        return base

    return [
        entry(
            "order_status", "Order status", "Orders",
            "Caller wants to know where their order is.", "",
            {
                "en-IN": ["where is my order", "I want to track my order",
                          "has my order been shipped"],
                "hi-IN": ["मेरा ऑर्डर कहाँ है", "ऑर्डर का status बताइए",
                          "mera order kab tak aayega"],
                "ta-IN": ["என் ஆர்டர் எங்கே இருக்கிறது", "ஆர்டர் status சொல்லுங்க",
                          "டெலிவரி எப்போது வரும்"],
                "te-IN": ["నా ఆర్డర్ ఎక్కడ ఉంది", "ఆర్డర్ status చెప్పండి",
                          "డెలివరీ ఎప్పుడు వస్తుంది"],
                "gu-IN": ["મારો ઓર્ડર ક્યાં છે", "ઓર્ડરનું status જણાવો",
                          "ડિલિવરી ક્યારે આવશે"],
            },
        ),
        entry(
            "talk_to_agent", "Talk to agent", "Support",
            "Caller asks for a human agent.", "handoff",
            {
                "en-IN": ["I want to talk to an agent", "connect me to customer care",
                          "can I speak to a person"],
                "hi-IN": ["मुझे एजेंट से बात करनी है", "कस्टमर केयर से बात कराइए",
                          "kisi insaan se baat karao"],
                "kn-IN": ["ನನಗೆ ಏಜೆಂಟ್ ಜೊತೆ ಮಾತನಾಡಬೇಕು", "ಕಸ್ಟಮರ್ ಕೇರ್ ಗೆ connect ಮಾಡಿ"],
                "ml-IN": ["എനിക്ക് ഏജന്റിനോട് സംസാരിക്കണം",
                          "കസ്റ്റമർ കെയറിലേക്ക് connect ചെയ്യൂ"],
            },
            fallbackBehavior="handoff", handoffEnabled=True,
        ),
        entry(
            "address_rejected", "Address rejected", "Workflow answers",
            "Caller says the address on file is wrong or has changed. A workflow "
            "answer: workflow branches reference it by its code.", ANSWER_ROUTE,
            {
                "en-IN": ["no, that is not my address", "the address is wrong",
                          "I have moved to a new address"],
                "hi-IN": ["नहीं, यह पता गलत है", "address galat hai", "मेरा पता बदल गया है"],
                "ta-IN": ["இல்லை, இந்த முகவரி தவறு", "address மாறிவிட்டது"],
                "te-IN": ["కాదు, ఈ చిరునామా తప్పు", "address మారింది"],
                "kn-IN": ["ಇಲ್ಲ, ಈ ವಿಳಾಸ ತಪ್ಪು", "address ಬದಲಾಗಿದೆ"],
                "ml-IN": ["അല്ല, ഈ വിലാസം തെറ്റാണ്", "address മാറി"],
                "gu-IN": ["ના, આ સરનામું ખોટું છે", "address બદલાઈ ગયું છે"],
            },
        ),
    ]


# ── parsing ──────────────────────────────────────────────────────────────────


class IntentFileError(Exception):
    """The file as a whole cannot be imported."""

    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class ImportedIntent:
    """One intent as written in the file. ``fields`` holds only what the file
    carries (package keys); references are ``{id, name}`` or None."""

    index: int
    line: int | None = None
    fields: dict = field(default_factory=dict)
    errors: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)

    def error(self, field_name: str, message: str) -> None:
        self.errors.append({"field": field_name, "message": message})

    def warn(self, field_name: str, message: str) -> None:
        self.warnings.append({"field": field_name, "message": message})


@dataclass
class ParsedFile:
    format: str
    intents: list[ImportedIntent] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def phrase_count(self) -> int:
        return sum(
            len(phrases)
            for item in self.intents
            for phrases in (item.fields.get("samplesByLanguage") or {}).values()
        )


def check_file_size(content: str) -> None:
    if len(content.encode("utf-8")) > MAX_FILE_BYTES:
        raise IntentFileError(
            f"The file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB. "
            "Split it into smaller files.", 413,
        )


def _check_limits(parsed: ParsedFile) -> ParsedFile:
    if len(parsed.intents) > MAX_INTENTS:
        raise IntentFileError(
            f"The file holds {len(parsed.intents):,} intents; one import takes at most "
            f"{MAX_INTENTS:,}. Split it into smaller files."
        )
    if parsed.phrase_count > MAX_PHRASES:
        raise IntentFileError(
            f"The file holds {parsed.phrase_count:,} training phrases; one import takes at "
            f"most {MAX_PHRASES:,}. Split it into smaller files."
        )
    return parsed


def parse_file(file_format: str, content: str) -> ParsedFile:
    """Parse and validate an import file. Raises :class:`IntentFileError`
    when the file itself is unusable; problems of one intent stay on it."""
    if not isinstance(content, str) or not content.strip().lstrip("\ufeff").strip():
        raise IntentFileError("The file is empty.")
    check_file_size(content)
    if file_format == "json":
        return _check_limits(_parse_json(content))
    if file_format == "csv":
        return _check_limits(_parse_csv(content))
    raise IntentFileError("Unsupported format. Use a JSON or a CSV file.")


def _reference(value, item: ImportedIntent, field_name: str) -> dict | None:
    if value is None or value == "":
        return None
    if isinstance(value, str):
        text = value.strip()
        return {"id": text, "name": text} if text else None
    if isinstance(value, dict):
        ref_id, name = value.get("id"), value.get("name")
        if (ref_id is not None and not isinstance(ref_id, str)) or (
                name is not None and not isinstance(name, str)):
            item.error(field_name, "A reference needs a text id or name.")
            return None
        ref_id, name = (ref_id or "").strip(), (name or "").strip()
        if not ref_id and not name:
            return None
        return {"id": ref_id or None, "name": name or None}
    item.error(field_name, 'Use null, a name, or {"id": ..., "name": ...}.')
    return None


def _text_field(raw: dict, key: str, limit: int, item: ImportedIntent) -> None:
    if key not in raw:
        return
    value = raw[key]
    if value is None:
        value = ""
    if not isinstance(value, str):
        item.error(key, "Must be text.")
        return
    value = value.strip()
    if len(value) > limit:
        item.error(key, f"Must be at most {limit} characters (it has {len(value)}).")
        return
    item.fields[key] = value


def _string_list(raw: dict, key: str, item: ImportedIntent) -> None:
    if key not in raw:
        return
    value = raw[key]
    if value is None:
        value = []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        item.error(key, "Must be a list of text values.")
        return
    item.fields[key] = list(dict.fromkeys(v.strip() for v in value if v.strip()))


def _read_entry(raw, index: int, line: int | None = None) -> ImportedIntent:
    """Validate one intent (package shape) with the limits of the intent API."""
    item = ImportedIntent(index=index, line=line)
    if not isinstance(raw, dict):
        item.error("intent", "Each intent must be an object.")
        return item

    _text_field(raw, "name", 100, item)
    _text_field(raw, "code", 80, item)
    _text_field(raw, "category", 80, item)
    _text_field(raw, "description", 500, item)
    _text_field(raw, "route", 200, item)
    for key in ("name", "code"):
        if item.fields.get(key) == "":
            del item.fields[key]

    if "samplesByLanguage" in raw and raw["samplesByLanguage"] is not None:
        try:
            item.fields["samplesByLanguage"] = clean_samples_by_language(raw["samplesByLanguage"])
        except SamplesError as exc:
            item.error("samplesByLanguage", exc.message)
    elif "samples" in raw and raw["samples"] is not None:
        try:
            item.fields["samplesByLanguage"] = clean_samples_by_language(
                {UNASSIGNED_LANGUAGE: raw["samples"]})
        except SamplesError as exc:
            item.error("samples", exc.message)

    if raw.get("languages") is not None:
        _string_list(raw, "languages", item)
        too_long = [c for c in item.fields.get("languages", []) if len(c) > LANGUAGE_CODE_MAX]
        if too_long:
            del item.fields["languages"]
            item.error("languages", f"Language codes are at most {LANGUAGE_CODE_MAX} characters.")
    _string_list(raw, "entities", item)
    _string_list(raw, "optionalEntities", item)

    threshold = raw.get("confidenceThreshold")
    if threshold is not None:
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) \
                or not 0 <= threshold <= 1:
            item.error("confidenceThreshold", "Must be a number between 0 and 1.")
        else:
            item.fields["confidenceThreshold"] = float(threshold)

    priority = raw.get("priority")
    if priority is not None:
        if isinstance(priority, float) and priority.is_integer():
            priority = int(priority)
        if isinstance(priority, bool) or not isinstance(priority, int) \
                or not 0 <= priority <= 1000:
            item.error("priority", "Must be a whole number between 0 and 1000.")
        else:
            item.fields["priority"] = priority

    if "fallbackBehavior" in raw:
        fallback = raw["fallbackBehavior"]
        if fallback in (None, ""):
            item.fields["fallbackBehavior"] = None
        elif fallback in FALLBACK_BEHAVIORS:
            item.fields["fallbackBehavior"] = fallback
        else:
            item.error("fallbackBehavior", f"Must be one of: {', '.join(FALLBACK_BEHAVIORS)}.")

    handoff = raw.get("handoffEnabled")
    if handoff is not None:
        if isinstance(handoff, bool):
            item.fields["handoffEnabled"] = handoff
        else:
            item.error("handoffEnabled", "Must be true or false.")

    status = raw.get("status")
    if status not in (None, ""):
        if status in STATUSES:
            item.fields["status"] = status
        else:
            item.error("status", f"Must be one of: {', '.join(STATUSES)}.")

    for key, legacy_key in (("workflow", "workflowId"), ("apiConnection", "apiConnectionId")):
        if key in raw:
            item.fields[key] = _reference(raw[key], item, key)
        elif legacy_key in raw:
            item.fields[key] = _reference(raw[legacy_key], item, key)
    if raw.get("routeWorkflow") is not None:
        item.fields["routeWorkflow"] = _reference(raw["routeWorkflow"], item, "routeWorkflow")

    knowledge = raw["knowledgeBases"] if "knowledgeBases" in raw else raw.get("kbIds", ...)
    if knowledge is not ...:
        if knowledge is None:
            knowledge = []
        if not isinstance(knowledge, list):
            item.error("knowledgeBases", "Must be a list of knowledge base references.")
        else:
            refs = [_reference(value, item, "knowledgeBases") for value in knowledge]
            item.fields["knowledgeBases"] = [ref for ref in refs if ref]
    return item


def _parse_json(content: str) -> ParsedFile:
    try:
        data = json.loads(content.lstrip("\ufeff"))
    except (ValueError, RecursionError):
        raise IntentFileError(
            "This file is not valid JSON. Select an intents JSON export, or start "
            "from the template."
        ) from None
    # An export saved straight from the API still carries the response envelope.
    if isinstance(data, dict) and isinstance(data.get("data"), dict) and "intents" not in data:
        data = data["data"]
    if isinstance(data, list):
        data = {"intents": data}
    if not isinstance(data, dict) or not isinstance(data.get("intents"), list):
        raise IntentFileError(
            f'This JSON is not an intents file (expected "format": "{FORMAT_ID}" with an '
            '"intents" list).'
        )
    if data.get("format") not in (None, FORMAT_ID):
        raise IntentFileError(
            f'This JSON is not an intents file (its format is "{data.get("format")}", '
            f'expected "{FORMAT_ID}").'
        )
    version = data.get("version")
    if version is not None and (isinstance(version, bool) or not isinstance(version, int)
                                or version > FORMAT_VERSION or version < 1):
        raise IntentFileError(
            f"This intents file has version {version!r}; this platform reads version "
            f"{FORMAT_VERSION}."
        )
    if len(data["intents"]) > MAX_INTENTS:
        raise IntentFileError(
            f"The file holds {len(data['intents']):,} intents; one import takes at most "
            f"{MAX_INTENTS:,}. Split it into smaller files."
        )
    parsed = ParsedFile(format="json")
    for index, raw in enumerate(data["intents"], start=1):
        parsed.intents.append(_read_entry(raw, index))
    return parsed


_TRUE_CELLS = {"true", "1", "yes", "y"}
_FALSE_CELLS = {"false", "0", "no", "n"}
_CSV_SETTING_COLUMNS = tuple(
    column for column in CSV_COLUMNS if column not in ("code", "language", "sample")
)


def _header_key(header: str) -> str:
    return re.sub(r"[\s-]+", "_", header.strip().lstrip("\ufeff").strip().lower())


def _name_key(name: str) -> str:
    return unicodedata.normalize("NFKC", name or "").strip().casefold()


def _split_cell(cell: str) -> list[str]:
    return [part.strip() for part in cell.split(CSV_LIST_SEPARATOR) if part.strip()]


def _csv_delimiter(text: str) -> str:
    header = text.split("\n", 1)[0]
    counts = {delimiter: header.count(delimiter) for delimiter in (",", ";", "\t")}
    best = max(counts, key=counts.get)
    return best if counts[best] else ","


def _parse_csv(content: str) -> ParsedFile:
    text = content.lstrip("\ufeff")
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=_csv_delimiter(text))
    parsed = ParsedFile(format="csv")
    try:
        header = next(reader, None)
        if header is None:
            raise IntentFileError("The file is empty.")
        columns = [_header_key(cell) for cell in header]
        known = [column for column in columns if column in CSV_COLUMNS]
        if "code" not in known and "name" not in known:
            raise IntentFileError(
                "This CSV has no 'code' or 'name' column in its first row. Download the "
                "CSV template to see the expected columns."
            )
        repeated = sorted({column for column in known if known.count(column) > 1})
        if repeated:
            raise IntentFileError(f"The CSV repeats the column(s): {', '.join(repeated)}.")
        unknown = [cell.strip() for cell, column in zip(header, columns)
                   if cell.strip() and column not in CSV_COLUMNS]
        if unknown:
            parsed.warnings.append(f"Ignored unknown column(s): {', '.join(unknown)}.")

        groups: dict[tuple[str, str], dict] = {}
        orphans: list[int] = []
        for row in reader:
            if not any(cell.strip() for cell in row):
                continue
            record = {
                column: _unguard_cell(cell.strip())
                for column, cell in zip(columns, row) if column in CSV_COLUMNS
            }
            code, name = record.get("code", ""), record.get("name", "")
            if not code and not name:
                orphans.append(reader.line_num)
                continue
            key = ("code", code.casefold()) if code else ("name", _name_key(name))
            group = groups.setdefault(key, {"line": reader.line_num, "rows": []})
            group["rows"].append((reader.line_num, record))
    except csv.Error as exc:
        raise IntentFileError(f"This CSV could not be read: {exc}.") from None

    has = set(known)
    for index, group in enumerate(groups.values(), start=1):
        parsed.intents.append(_read_csv_group(group, has, index))
    for line in orphans:
        item = ImportedIntent(index=len(parsed.intents) + 1, line=line)
        item.error("code", f"Line {line} has neither a code nor a name.")
        parsed.intents.append(item)
    return parsed


def _read_csv_group(group: dict, has: set[str], index: int) -> ImportedIntent:
    """Rows sharing a code are one intent: settings come from the first row
    that has a value, every row with a sample adds a phrase."""
    rows = group["rows"]
    first: dict[str, tuple[int, str]] = {}
    conflicts: list[tuple[str, str]] = []
    for line, record in rows:
        for column in ("code",) + _CSV_SETTING_COLUMNS:
            value = record.get(column, "")
            if not value:
                continue
            if column not in first:
                first[column] = (line, value)
            elif value != first[column][1] and not (
                    column == "code" and value.casefold() == first[column][1].casefold()):
                conflicts.append((column, (
                    f"Line {line}: '{column}' is '{value}', but line {first[column][0]} "
                    f"says '{first[column][1]}'. The first value is used."
                )))
    cell = {column: value for column, (_, value) in first.items()}

    raw: dict = {}
    cell_errors: list[tuple[str, str]] = []
    for column in ("code", "name"):
        if cell.get(column):
            raw[column] = cell[column]
    for column in ("category", "description", "route"):
        if column in has:
            raw[column] = cell.get(column, "")
    if "sample" in has:
        by_language: dict[str, list[str]] = {}
        for _, record in rows:
            if record.get("sample"):
                by_language.setdefault(
                    record.get("language") or UNASSIGNED_LANGUAGE, []).append(record["sample"])
        raw["samplesByLanguage"] = by_language
    if cell.get("confidence_threshold"):
        text = cell["confidence_threshold"]
        try:
            raw["confidenceThreshold"] = float(text.replace(",", ".") if "." not in text else text)
        except ValueError:
            cell_errors.append(("confidenceThreshold", f"'{text}' is not a number."))
    if cell.get("priority"):
        try:
            raw["priority"] = float(cell["priority"])
        except ValueError:
            cell_errors.append(("priority", f"'{cell['priority']}' is not a whole number."))
    if cell.get("handoff_enabled"):
        flag = cell["handoff_enabled"].lower()
        if flag in _TRUE_CELLS or flag in _FALSE_CELLS:
            raw["handoffEnabled"] = flag in _TRUE_CELLS
        else:
            cell_errors.append(("handoffEnabled", f"'{cell['handoff_enabled']}' is not true or false."))
    if cell.get("status"):
        raw["status"] = cell["status"].lower()
    if "fallback_behavior" in has:
        raw["fallbackBehavior"] = cell.get("fallback_behavior", "").lower()
    if "workflow" in has:
        raw["workflow"] = cell.get("workflow", "")
    if "api_connection" in has:
        raw["apiConnection"] = cell.get("api_connection", "")
    if "knowledge_bases" in has:
        raw["knowledgeBases"] = _split_cell(cell.get("knowledge_bases", ""))
    if "entities" in has:
        raw["entities"] = _split_cell(cell.get("entities", ""))
    if "optional_entities" in has:
        raw["optionalEntities"] = _split_cell(cell.get("optional_entities", ""))
    if cell.get("languages"):
        raw["languages"] = _split_cell(cell["languages"])

    item = _read_entry(raw, index, line=group["line"])
    for field_name, message in cell_errors:
        item.error(field_name, message)
    for column, message in conflicts:
        item.warn(column, message)
    return item


# ── planning ─────────────────────────────────────────────────────────────────


@dataclass
class PlannedIntent:
    """What importing one file intent into the target bot does."""

    source: ImportedIntent
    action: str = "error"            # create | update | skip | error
    existing: dict | None = None     # the target bot's intent it matches
    restore_id: str | None = None    # archived intent of that name a create brings back
    values: dict = field(default_factory=dict)  # Intent column -> value to write
    errors: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)
    reason: str = ""

    def error(self, field_name: str, message: str) -> None:
        self.errors.append({"field": field_name, "message": message})

    def warn(self, field_name: str, message: str) -> None:
        self.warnings.append({"field": field_name, "message": message})


def derive_code(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:80]


_CREATE_DEFAULTS = {
    "category": None, "description": "", "samples": [], SAMPLES_COLUMN: {},
    "languages": [], "confidence_threshold": 0.7, "route": "", "entities": [],
    "optional_entities": [], "workflow_id": None, "api_connection_id": None,
    "kb_ids": [], "priority": 100, "fallback_behavior": None, "handoff_enabled": False,
}
_PLAIN_FIELDS = (
    ("description", "description"), ("confidenceThreshold", "confidence_threshold"),
    ("priority", "priority"), ("handoffEnabled", "handoff_enabled"),
    ("entities", "entities"), ("optionalEntities", "optional_entities"),
)


def plan_import(parsed: ParsedFile, existing: list[dict], catalog: ReferenceCatalog,
                duplicates: str = "skip") -> list[PlannedIntent]:
    """Decide, per file intent, whether it creates, updates or skips, and the
    exact column values to write. ``existing`` lists every intent of the
    target bot, archived ones included:
    ``{id, code, name, isDeleted, samples, languages}``.

    A file intent matches a live intent by code (case-insensitive), else by
    name. An update never changes the matched intent's code, because workflow
    branches reference intents by code."""
    live = [row for row in existing if not row.get("isDeleted")]
    live_by_code = {(row.get("code") or "").casefold(): row for row in live if row.get("code")}
    live_by_name = {_name_key(row["name"]): row for row in live}
    any_by_name = {_name_key(row["name"]): row for row in existing}
    any_by_name.update(live_by_name)

    seen_codes: dict[str, int] = {}
    seen_names: dict[str, int] = {}
    claimed: dict[str, int] = {}
    plan: list[PlannedIntent] = []

    for item in parsed.intents:
        planned = PlannedIntent(source=item, errors=list(item.errors), warnings=list(item.warnings))
        plan.append(planned)
        fields = item.fields
        code, name = fields.get("code") or "", fields.get("name") or ""
        code_key, name_key = code.casefold(), _name_key(name)
        if not code and not name:
            if not planned.errors:
                planned.error("name", "A code or a name is required.")
            continue

        match = live_by_code.get(code_key) if code else None
        if match is None and name:
            match = live_by_name.get(name_key)
        planned.existing = (
            {"id": match["id"], "name": match["name"], "code": match.get("code") or ""}
            if match else None
        )

        duplicate_of = None
        if code and code_key in seen_codes:
            duplicate_of = ("code", f"Entry {seen_codes[code_key]} of this file has the same code '{code}'.")
        elif name and name_key in seen_names:
            duplicate_of = ("name", f"Entry {seen_names[name_key]} of this file has the same name '{name}'.")
        elif match is not None and match["id"] in claimed:
            duplicate_of = ("name", (
                f"Entry {claimed[match['id']]} of this file already targets the intent "
                f"'{match['name']}'."
            ))
        if code:
            seen_codes.setdefault(code_key, item.index)
        if name:
            seen_names.setdefault(name_key, item.index)
        if match is not None:
            claimed.setdefault(match["id"], item.index)
        if duplicate_of is not None:
            planned.error(*duplicate_of)
            continue

        if match is not None and duplicates != "update":
            planned.action = "skip"
            planned.reason = (
                f"An intent with this {'code' if code and (match.get('code') or '').casefold() == code_key else 'name'} "
                "already exists on this bot."
            )
            planned.errors, planned.warnings = [], []
            continue

        values = planned.values
        if match is not None:
            if name and name != match["name"]:
                other = any_by_name.get(name_key)
                if other is not None and other["id"] != match["id"]:
                    planned.error("name", (
                        f"Cannot rename '{match['name']}' to '{name}': "
                        f"{'an archived' if other.get('isDeleted') else 'another'} intent of this "
                        "bot already has that name."
                    ))
                else:
                    values["name"] = name
            current_code = match.get("code") or ""
            if code and current_code and current_code.casefold() != code_key:
                planned.warn("code", (
                    f"The existing code '{current_code}' is kept: workflow branches "
                    "reference intents by code."
                ))
            elif code and not current_code:
                values["code"] = code
        else:
            if not name:
                planned.error("name", "A name is required to create an intent.")
            final_code = code or derive_code(name)
            if not code and final_code:
                if final_code in live_by_code or final_code in seen_codes:
                    planned.error("code", (
                        f"The code '{final_code}' derived from the name is already used by "
                        "another intent. Set an explicit code."
                    ))
                seen_codes.setdefault(final_code, item.index)
            values["name"] = name
            values["code"] = final_code or None
            archived = any_by_name.get(name_key)
            if archived is not None and archived.get("isDeleted"):
                planned.restore_id = archived["id"]
                planned.warn("name", (
                    f"An archived intent named '{archived['name']}' exists on this bot; it "
                    "is restored with this configuration."
                ))

        if "category" in fields:
            values["category"] = fields["category"] or None
        for key, column in _PLAIN_FIELDS:
            if key in fields:
                values[column] = fields[key]
        if "fallbackBehavior" in fields:
            values["fallback_behavior"] = fields["fallbackBehavior"]

        wanted = set(fields.get("entities") or []) | set(fields.get("optionalEntities") or [])
        missing = sorted(wanted - catalog.entity_names)
        if missing:
            planned.error("entities", f"Unknown entities: {', '.join(missing)}. Create them first.")

        by_language = fields.get("samplesByLanguage")
        if by_language is not None:
            values[SAMPLES_COLUMN] = by_language
            values["samples"] = flatten_samples(by_language)
            unknown = sorted(set(sample_languages(by_language)) - catalog.language_codes)
            if unknown:
                planned.warn("samplesByLanguage", (
                    f"Unknown language code(s): {', '.join(unknown)}. The phrases are "
                    "imported as written."
                ))
            if match is not None:
                kept = {normalize_phrase(phrase) for phrase in values["samples"]}
                removed = [
                    phrase for phrase in match.get("samples") or []
                    if isinstance(phrase, str) and normalize_phrase(phrase) not in kept
                ]
                if removed:
                    planned.warn("samplesByLanguage", (
                        f"{len(removed)} existing training phrase(s) are not in the file "
                        "and will be removed."
                    ))
        if "languages" in fields:
            values["languages"] = fields["languages"]
            unknown = sorted(set(fields["languages"]) - catalog.language_codes - {UNASSIGNED_LANGUAGE})
            if unknown:
                planned.warn("languages", f"Unknown language code(s): {', '.join(unknown)}.")
        elif by_language is not None:
            values["languages"] = merge_languages(
                match.get("languages") if match else [], by_language)

        _plan_references(planned, catalog)

        if match is None:
            for column, default in _CREATE_DEFAULTS.items():
                values.setdefault(column, list(default) if isinstance(default, list)
                                  else dict(default) if isinstance(default, dict) else default)
        if "status" in fields:
            values["status"] = fields["status"]
        elif match is None:
            values["status"] = "needs_samples" if len(values["samples"]) < 3 else "active"

        if planned.errors:
            planned.action = "error"
            planned.values = {}
        else:
            planned.action = "update" if match is not None else "create"
    return plan


def _plan_references(planned: PlannedIntent, catalog: ReferenceCatalog) -> None:
    fields, values = planned.source.fields, planned.values

    def resolve(ref: dict, items: list[dict], is_own, kind: str, field_name: str) -> str | None:
        resolved, error, warning = _resolve_reference(ref, items, is_own, kind)
        if error:
            planned.error(field_name, error)
        if warning:
            planned.warn(field_name, warning)
        return resolved

    if "workflow" in fields:
        ref = fields["workflow"]
        values["workflow_id"] = (
            resolve(ref, catalog.workflows, catalog.own_workflow, "workflow", "workflow")
            if ref else None
        )
    if "apiConnection" in fields:
        ref = fields["apiConnection"]
        values["api_connection_id"] = (
            resolve(ref, catalog.api_connections, catalog.own_api_connection,
                    "API connection", "apiConnection")
            if ref else None
        )
    if "knowledgeBases" in fields:
        resolved = [
            resolve(ref, catalog.knowledge_bases, catalog.own_knowledge_base,
                    "knowledge base", "knowledgeBases")
            for ref in fields["knowledgeBases"]
        ]
        values["kb_ids"] = list(dict.fromkeys(kb_id for kb_id in resolved if kb_id))

    if "route" not in fields:
        return
    route = fields["route"]
    values["route"] = route
    if not route.startswith("workflow:"):
        return
    target = route.split(":", 1)[1].strip()
    route_ref = fields.get("routeWorkflow")
    workflow_ref = fields.get("workflow")
    if route_ref is None and workflow_ref and workflow_ref.get("id") == target:
        if values.get("workflow_id"):
            values["route"] = f"workflow:{values['workflow_id']}"
        return
    if route_ref is None and any(item["id"] == target for item in catalog.workflows):
        route_ref = {"id": target, "name": None}
    if route_ref is not None:
        resolved = resolve(route_ref, catalog.workflows, catalog.own_workflow, "workflow", "route")
        if resolved:
            values["route"] = f"workflow:{resolved}"
        return
    own = [item for item in catalog.workflows if catalog.own_workflow(item)]
    lowered = target.lower()
    if any(slugify_workflow_name(item.get("name") or "") == lowered
           or (item.get("name") or "").strip().lower() == lowered for item in own):
        return
    planned.warn("route", (
        f"Route '{route}' does not match a saved workflow of this bot. It is kept as "
        "written and only works if a built-in flow has that name."
    ))


_VALUE_KEYS = {
    "name": "name", "code": "code", "category": "category", "description": "description",
    SAMPLES_COLUMN: "samplesByLanguage", "languages": "languages",
    "confidence_threshold": "confidenceThreshold", "route": "route",
    "workflow_id": "workflowId", "api_connection_id": "apiConnectionId", "kb_ids": "kbIds",
    "entities": "entities", "optional_entities": "optionalEntities", "priority": "priority",
    "fallback_behavior": "fallbackBehavior", "handoff_enabled": "handoffEnabled",
    "status": "status",
}
_SOURCE_KEYS = (
    "name", "code", "category", "description", "samplesByLanguage", "languages",
    "confidenceThreshold", "route", "entities", "optionalEntities", "priority",
    "fallbackBehavior", "handoffEnabled", "status",
)


def describe_planned(planned: PlannedIntent) -> dict:
    """One row of the import preview."""
    fields = planned.source.fields
    if planned.values:
        intent = {key: planned.values[column] for column, key in _VALUE_KEYS.items()
                  if column in planned.values}
    else:
        intent = {key: fields[key] for key in _SOURCE_KEYS if key in fields}
    by_language = intent.get("samplesByLanguage") or {}
    existing = planned.existing or {}
    return {
        "index": planned.source.index,
        "line": planned.source.line,
        "code": intent.get("code") or existing.get("code") or fields.get("code") or "",
        "name": intent.get("name") or fields.get("name") or existing.get("name") or "",
        "action": planned.action,
        "reason": planned.reason,
        "existing": planned.existing,
        "restoresArchived": planned.restore_id is not None,
        "phraseCount": sum(len(phrases) for phrases in by_language.values()),
        "phrasesByLanguage": {language: len(phrases) for language, phrases in by_language.items()},
        "intent": intent,
        "errors": planned.errors,
        "warnings": planned.warnings,
    }


def describe_plan(parsed: ParsedFile, plan: list[PlannedIntent], duplicates: str) -> dict:
    """The import preview: every file intent with its action, and totals."""
    items = [describe_planned(planned) for planned in plan]
    count = lambda action: sum(1 for item in items if item["action"] == action)  # noqa: E731
    return {
        "format": parsed.format,
        "duplicates": duplicates,
        "totals": {
            "intents": len(items),
            "phrases": sum(item["phraseCount"] for item in items),
            "create": count("create"),
            "update": count("update"),
            "skip": count("skip"),
            "error": count("error"),
            "warnings": sum(len(item["warnings"]) for item in items) + len(parsed.warnings),
        },
        "fileWarnings": parsed.warnings,
        "items": items,
    }
