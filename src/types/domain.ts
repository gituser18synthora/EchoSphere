/* ============================================================
   AUREXION EchoSphere — Domain model
   Every API-facing shape in the app is typed here. The mock
   service layer (src/services) implements these contracts; the
   real backend replaces the implementation, not the types.
   ============================================================ */

export type Role = "super_admin" | "tenant_admin" | "tenant_user";

/* ---------- Session / RBAC ---------- */

export interface SessionUserInfo {
  id: string;
  name: string;
  firstName?: string;
  lastName?: string;
  email: string;
  phone?: string;
  avatarUrl?: string;
  locale?: string;
  timezone?: string;
  role: Role;
  roleName: string;
  tenantId: string | null;
  tenantName?: string | null;
  permissions: string[];
  status: string;
  lastLoginAt?: string | null;
  requiresPasswordChange?: boolean;
  passwordChangedAt?: string | null;
}

export interface RoleInfo {
  id: string;
  code: string;
  name: string;
  description: string;
  scope: "platform" | "tenant";
  permissions: string[];
  permissionCount: number;
  members: number;
  permissionsCustomized?: boolean;
}

export interface PermissionInfo {
  id: string; code: string; name: string; category: string; description: string;
}

export interface SecurityUserFilters {
  scope?: "platform" | "tenant" | "all"; tenantId?: string; roleCode?: string;
  status?: string; search?: string; page?: number; pageSize?: number;
}

export interface AuditFilters {
  search?: string; actor?: string; action?: string; tenantId?: string;
  entityType?: string; dateFrom?: string; dateTo?: string; page?: number; pageSize?: number;
}

export interface AuditDetail extends AuditEvent {
  userId?: string | null; tenantId?: string | null;
  previousValue: unknown; newValue: unknown;
}

export interface SipTrunk {
  id: string;
  name: string;
  provider: string;
  region: string;
  capacityLines: number;
  activeCalls: number;
  failurePct: number;
  status: string;
}

/* Provider-specific settings object, validated server-side against the model's paramsSchema. */
export type ProviderSettingValue = string | number | boolean | number[] | string[] | ProviderSettings;
export interface ProviderSettings {
  [key: string]: ProviderSettingValue;
}

/** Per-language voice override; legacy entries may still be plain voice-id strings. */
export interface LanguageVoiceOverride {
  provider: string;
  model: string;
  voice: string;
  params?: ProviderSettings;
}

export interface AudioTransportSettings {
  codec: string;
  sampleRate: number;
}

export interface AudioSettings {
  browser?: AudioTransportSettings;
  telephony?: AudioTransportSettings;
}

/** Sparse platform -> tenant -> bot natural-conversation overrides. */
export interface HumanSpeechSettings {
  enabled?: boolean;
  thinking_fillers?: boolean;
  acknowledgements?: boolean;
  backchannels?: boolean;
  prosody_variation?: boolean;
  gender_agreement?: boolean;
  micro_pauses?: boolean;
  self_correction?: boolean;
  /** Master switch of the nonverbal breath family (pre-reply breath, in-reply sentence breath). Independent of filler_words. */
  breathing?: boolean;
  /** Master switch of the spoken filler-word family (acknowledgement, voiced/spoken wait cues, question beat, tool prefaces). Independent of breathing. */
  filler_words?: boolean;
  /** Pre-rendered, voice-gender-matched breath while a reply is still on its way (under breathing). */
  latency_fillers?: boolean;
  /** Rare soft breath before a long or verification sentence inside a reply (pause mode, under breathing). */
  sentence_breaths?: boolean;
  /** Breathing clip volume adjustment in dB; 0 preserves the original level. */
  breath_gain_db?: number;
  thinking_filler_probability?: number;
  acknowledgement_probability?: number;
  tool_ack_probability?: number;
  backchannel_probability?: number;
  micro_pause_probability?: number;
  self_correction_probability?: number;
  sentence_breath_probability?: number;
  min_long_turn_for_backchannel_ms?: number;
  min_gap_between_backchannels_ms?: number;
  max_backchannels_per_call?: number;
  /** Quiet after the caller stops (ms) before a latency filler may play. */
  latency_filler_delay_ms?: number;
  /** Long-wait escalation: voiced "hmm" then a spoken "one second" cue in the bot's voice (under filler_words). */
  latency_filler_ladder?: boolean;
  adaptive_latency_cues?: boolean;
  /** Chance (0..1) that a long wait gets a voiced cue at all; below it the wait stays silent or a breath. */
  latency_cue_probability?: number;
  /** Time after the caller stops (ms) before the voiced "hmm" cue may play. */
  latency_filler_hmm_ms?: number;
  /** Time after the caller stops (ms) before the spoken "one second" cue may play. */
  latency_filler_spoken_ms?: number;
  /** Which pre-rendered sound covers the gap before a reply. */
  latency_filler_kind?: FillerSoundKind;
  /** Per kind and voice gender: which clips may play (primary first, then alternates). Empty = all rotate. */
  filler_audio_selection?: FillerAudioSelection;
  /** Per language: which voiced "hmm" cue texts the long-wait rung may use. Empty = language default. */
  latency_filler_cue_selection?: CueSelection;
  /** Quiet office / call-centre room sound under the whole call, pauses included (every TTS provider). Default off. */
  background_ambience?: boolean;
  /** Which room sound (stable preset id, never a file). Default "office". */
  background_ambience_preset?: AmbiencePresetId;
  /** Room sound volume 0–100 (0 mutes, 50 = standard level); the runtime maps it to dB below speech. */
  background_ambience_volume?: number;
  /** Smart filler: the acknowledgement is timed by the turn instead of one shared delay. Default off. */
  smart_filler?: boolean;
  /** "auto": never starts the word once the reply's speech is being prepared; "fixed": plays at the delay. */
  smart_filler_mode?: SmartFillerMode;
  /** Quiet after the caller stops (ms) before the smart filler's word (300–3000). */
  smart_filler_delay_ms?: number;
  /** No word on a turn a fixed rule answers without the model. */
  smart_filler_skip_fixed?: boolean;
  /** Never a word on two turns in a row. */
  smart_filler_no_consecutive?: boolean;
  /** Vary the word from turn to turn (off = always the first word of the pool). */
  smart_filler_rotation?: boolean;
}

export type SmartFillerMode = "auto" | "fixed";

/** A background-sound preset id from the backend registry (shared/audio/ambience_presets.py). */
export type AmbiencePresetId = string;

/** One background sound as the backend registry lists it. Only
 *  `productionEnabled` presets are offered for selection; the others are
 *  listed so a value saved earlier can still be shown by name. */
export interface AmbiencePresetOption {
  id: AmbiencePresetId;
  label: string;
  description: string;
  productionEnabled: boolean;
}

export type FillerSoundKind = "breath" | "inhale" | "exhale" | "inhale_exhale";
export type FillerGender = "male" | "female" | "neutral";
/** One selection: the preferred clip/cue plus optional alternates that rotate with it. */
export interface AudioChoice {
  primary?: string;
  alternates?: string[];
}
export type FillerAudioSelection = Partial<Record<FillerSoundKind, Partial<Record<FillerGender, AudioChoice>>>>;
export type CueSelection = Record<string, AudioChoice>;
type HumanSpeechObjectKey = "latency_filler_kind" | "filler_audio_selection" | "latency_filler_cue_selection";
export type HumanSpeechEffectiveSettings =
  Required<Omit<HumanSpeechSettings, HumanSpeechObjectKey>> & Pick<HumanSpeechSettings, HumanSpeechObjectKey>;

export interface FillerAudioClip {
  id: string;
  label: string;
  source: "recording" | "synthesized";
  kind: FillerSoundKind;
  gender: FillerGender;
  durationMs: number;
  requiresSelection?: boolean;
}
export interface FillerCueOption { id: string; text: string; ready: boolean }
export interface NaturalConversationAudio {
  sampleRate: number;
  kinds: { id: FillerSoundKind; label: string }[];
  cueKinds: { id: "hmm" | "wait"; label: string }[];
  genders: FillerGender[];
  /** The voice the runtime speaks each bot language with — its gender decides which clips are eligible. */
  voices: { language: string; voiceName: string; gender: FillerGender; provider: string; model: string; voice: string }[];
  clips: Record<FillerSoundKind, Record<FillerGender, FillerAudioClip[]>>;
  cues: Record<string, { language: string; options: Record<"hmm" | "wait", FillerCueOption[]>; defaultSelection: AudioChoice | null }>;
  effective: { latencyFillerKind: FillerSoundKind; fillerAudioSelection: FillerAudioSelection; latencyFillerCueSelection: CueSelection };
}
export type HumanSpeechSettingKey = keyof HumanSpeechSettings;
export type HumanSpeechSettingSource = "platform" | "tenant" | "bot";
export type HumanSpeechSources = Record<HumanSpeechSettingKey, HumanSpeechSettingSource>;

export interface SttAutoDetectLanguage {
  value: boolean | null;
  effective: boolean;
  source: "explicit" | "derived";
  derivedDefault: boolean;
  languages: string[];
}

export interface VoiceSettings {
  botId: string;
  voiceId: string | null;
  speed: number;
  pauseMs: number;
  empathy: number;
  energy: number;
  /** Per-locale overrides + reserved key "default" holding the default locale string. */
  languageVoiceMap: Record<string, string | LanguageVoiceOverride>;
  /* Runtime engine overrides — null/empty means "use the platform default" */
  sttProvider: string | null;
  sttModel: string | null;
  /** Platform locale code, or "" for auto-detect. */
  sttLanguage: string | null;
  sttSettings: ProviderSettings;
  /** Effective STT auto-detect state: the persisted tri-state value, the
      effective boolean, whether it is explicit or derived, and the derived
      (multilingual → on) default. Absent in older API responses. */
  sttAutoDetectLanguage?: SttAutoDetectLanguage;
  ttsProvider: string | null;
  ttsModel: string | null;
  ttsVoice: string | null;
  ttsSettings: ProviderSettings;
  llmProvider: string | null;
  llmModel: string | null;
  llmSettings: ProviderSettings;
  fallbackProvider: string | null;
  fallbackModel: string | null;
  fallbackVoice: string | null;
  audioSettings: AudioSettings;
  /**
   * Goal Engine configuration (role, domain, goals, allowedTopics,
   * restrictedTopics, identity, slots, outOfScope, …). Empty object means
   * the runtime derives a safe default from the published prompt, intents
   * and domain policy.
   */
  goalPolicy: Record<string, unknown> & { endCall?: GoalPolicyEndCall };
  /** Sparse bot overrides; empty means inherit tenant/platform. */
  humanSpeech: HumanSpeechSettings;
  humanSpeechEffective: HumanSpeechEffectiveSettings;
  humanSpeechSources: HumanSpeechSources;
  humanSpeechInherited: HumanSpeechEffectiveSettings;
  humanSpeechInheritedSources: HumanSpeechSources;
  /** Background sounds from the backend registry (older API: absent). */
  ambiencePresets?: AmbiencePresetOption[];
}

/** goal_policy.endCall — lets a generic bot hang up after its goodbye when a
 *  confident Goal Engine decision says end_call (default wrong_person, ≥0.9).
 *  Missing = OFF. The UI edits only `enabled`, through its own PATCH. */
export interface GoalPolicyEndCall {
  enabled?: boolean;
  signals?: string[];
  minConfidence?: number;
}

export interface EndCallToggleResult {
  botId: string;
  /** Effective switch after the save (an invalid stored config reads OFF). */
  enabled: boolean;
}

/* ---------- Provider catalog (database-driven) ---------- */

export type VoiceCapability = "stt" | "tts" | "llm" | "embedding";

export interface ProviderInfo {
  code: string;
  name: string;
  capability: VoiceCapability;
  description: string;
  requiresApiKey: boolean;
  hasCredentials: boolean;
  /** TTS providers with a public voice-cloning API (e.g. ElevenLabs IVC). */
  supportsCloning?: boolean;
}

export interface ParamSpec {
  type: "number" | "integer" | "boolean" | "enum" | "string" | "int_list" | "string_list";
  /** Specialized control ("dictionary") rendered outside the generic fields. */
  widget?: string;
  /** Display grouping hint (e.g. "pronunciation"). */
  section?: string;
  min?: number;
  max?: number;
  step?: number;
  default?: ProviderSettingValue;
  /** Enum choices; numeric values stay numbers on the wire (e.g. Eleven v3 stability 0.0/0.5/1.0). */
  values?: (string | number)[];
  /** Optional display names per enum value, keyed by String(value) (e.g. {"0.5": "Natural"}). */
  labels?: Record<string, string>;
  label: string;
  help?: string;
  advanced?: boolean;
  fixed?: boolean;
  optional?: boolean;
  max_items?: number;
  max_length?: number;
  /** string_list only: render a multi-line editor (one entry per line) instead of a one-line comma list. */
  multiline?: boolean;
}

export interface ProviderModelInfo {
  code: string;
  displayName: string;
  /** Concise operator-facing summary (quality/latency/streaming traits). */
  description?: string | null;
  provider: string;
  capability: VoiceCapability;
  /** Provider-native language codes; [] = language-agnostic. */
  languages: string[];
  codecs: string[];
  sampleRates: number[];
  streaming: boolean;
  paramsSchema: Record<string, ParamSpec>;
  /** TTS only: [min, max] of the model's own speed control (Sarvam `pace`,
      ElevenLabs `speed`), which Delivery tuning's speaking speed maps onto.
      null/absent means the model has no speed control (e.g. eleven_v3). */
  speedRange?: [number, number] | null;
  isDefault: boolean;
}

export interface ModelLanguagesInfo {
  /** Platform locale codes, already intersected with enabled platform languages. */
  languages: { code: string; name: string; nativeName: string | null }[];
  supportsAutoDetect: boolean;
  languageAgnostic: boolean;
}

export interface VoiceOption {
  id: string;
  name: string;
  gender: string;
  provider: string;
  providerVoiceId: string | null;
  /** [] = any language. */
  languages: string[];
  modelCodes: string[];
  locale: string | null;
  premium: boolean;
  isDefault: boolean;
  status: string;
  providerSettings: Record<string, unknown>;
  sampleText: string | null;
  /** "cloned" = tenant-created voice clone; "platform" = curated catalog voice. */
  source?: "platform" | "cloned";
}

export interface ValidateConfigResult {
  valid: boolean;
  errors: string[];
  warnings: string[];
}

export interface ProviderTestResult {
  ok: boolean;
  latencyMs?: number;
  error?: string;
  message?: string;
}

export interface TtsPreviewResult {
  audioBase64: string;
  mimeType: string;
  sampleRate: number;
  ttfaMs: number;
  totalMs: number;
  provider: string;
  voice: string;
}

/* ---------- Voice runtime ---------- */

export interface VoiceSessionInfo {
  sessionId: string;
  botId: string;
  channel: string;
  wsPath: string;
  workerPort: number;
  /** Public ws(s):// base from VOICE_PUBLIC_WS_BASE; empty = derive it. */
  wsBase?: string;
  expiresInSeconds: number;
}

export interface VoiceCatalog {
  providers: { stt: string[]; tts: string[]; llm: string[] };
  defaults: {
    stt: { provider: string; model: string };
    tts: { provider: string; model: string; voice: string };
    llm: { provider: string; model: string };
  };
  telephonyProviders: string[];
}

export interface TenantSettings {
  tenantId: string;
  displayName: string | null;
  timezone: string;
  defaultLanguages: string[];
  branding: { assistantName?: string; accent?: string };
  businessHours: Record<string, { open: string; close: string; closed?: boolean }>;
  holidays: { name: string; date: string }[];
  notifications: { id: string; label: string; enabled: boolean }[];
  security: { sso?: boolean; mfa?: boolean };
  retentionDays: number;
  /** Sparse tenant overrides; empty means inherit platform. */
  humanSpeech: HumanSpeechSettings;
  humanSpeechEffective: HumanSpeechEffectiveSettings;
  humanSpeechSources: HumanSpeechSources;
  humanSpeechInherited: HumanSpeechEffectiveSettings;
  humanSpeechInheritedSources: HumanSpeechSources;
  /** Background sounds from the backend registry (older API: absent). */
  ambiencePresets?: AmbiencePresetOption[];
}

export type TurnDetectionMode = "system_default" | "recommended" | "custom";
export type TurnDetectionTransport = "browser" | "telephony";
export type TurnDetectionGroup = "turn_detection" | "noise_gate";
export type TurnDetectionValues = Record<TurnDetectionGroup, Record<string, number>>;
export type TurnDetectionOverrides = Partial<Record<
  TurnDetectionTransport,
  Partial<Record<TurnDetectionGroup, Record<string, number | boolean>>>
>>;

export interface TurnDetectionField {
  group: TurnDetectionGroup;
  key: string;
  section: string;
  label: string;
  description: string;
  input: "slider" | "number" | "toggle" | "select";
  valueType: "number" | "integer" | "boolean";
  unit: string;
  min: number;
  max: number;
  step: number;
  default: Record<TurnDetectionTransport, number>;
  recommended: Record<TurnDetectionTransport, number>;
}

export interface TurnDetectionConfig {
  schemaVersion: number;
  mode: TurnDetectionMode;
  overrides: TurnDetectionOverrides;
  effective: Record<TurnDetectionTransport, TurnDetectionValues>;
  transports: { id: TurnDetectionTransport; label: string; description: string }[];
  sections: { id: string; label: string; description: string }[];
  modes: { id: TurnDetectionMode; label: string; description: string }[];
  fields: TurnDetectionField[];
}

export type Severity = "good" | "warning" | "serious" | "critical" | "neutral";

export type BotStatus =
  | "draft"
  | "in_review"
  | "approved"
  | "published"
  | "rolled_back"
  | "archived";

export type ReleaseStage = "draft" | "review" | "approved" | "published" | "rolled_back";

export interface Kpi {
  label: string;
  value: string;
  delta?: number; // percent vs previous period
  deltaLabel?: string;
  spark?: number[];
  intent?: "up-good" | "down-good" | "neutral"; // which direction is good; neutral = none
}

/* ---------- Tenancy ---------- */

export type TenantStatus = "active" | "trial" | "suspended" | "provisioning";
export type PlanTier = "starter" | "growth" | "enterprise";

/** A tenant's long-lived, read-only integration credential. The plaintext
    `token` is present only in the response that generated it (create tenant,
    rotate); afterwards only the display `prefix` is known. */
export interface TenantApiToken {
  configured: boolean;
  id?: string | null;
  name?: string | null;
  prefix?: string | null;
  status?: "active" | "revoked" | null;
  createdAt?: string | null;
  lastUsedAt?: string | null;
  revokedAt?: string | null;
  serviceAccountEmail?: string | null;
  role?: string | null;
  readOnly?: boolean;
  token?: string | null;
  /** Revoke response only: how many tokens were revoked. */
  revoked?: number;
}

export interface Tenant {
  id: string;
  name: string;
  code?: string;
  domain: string;
  industry: string;
  region: string;
  aiProfileCode?: string;
  /** Assigned guardrail profile id ("" → platform-mandatory rules only). */
  guardrailProfileId: string;
  /** Summary of the assigned profile — readable even after deactivation. */
  guardrailProfile: GuardrailProfileSummary | null;
  defaultLanguages: string[];
  /** "" while the tenant has no subscription. */
  plan: PlanTier | "";
  status: TenantStatus;
  createdAt: string;
  users: number;
  bots: number;
  callsMonth: number;
  minutesMonth: number;
  mrr: number;
  aiCostMonth: number;
  health: Severity;
  adminEmail: string;
  /** Generate the AI call summary / outcome / NBA after each call. */
  callSummaryEnabled: boolean;
  /** Inject the customer's previous call summary into new calls. */
  usePreviousCallSummary: boolean;
  website?: string;
  contactName?: string;
  contactPhone?: string;
  address?: string;
  country?: string;
}

/* ---------- Tenant profile (field-level permissions) ---------- */

export interface TenantProfile {
  tenantId: string;
  name: string;
  displayName: string;
  code: string;
  domain: string;
  industry: string;
  website: string;
  contactName: string;
  contactEmail: string;
  contactPhone: string;
  address: string;
  country: string;
  timezone: string;
  defaultLanguages: string[];
  branding: Record<string, string>;
  supportEmail: string;
  supportPhone: string;
  workingHours: Record<string, { open: string; close: string; closed?: boolean }>;
  /* Read-only for Tenant Admin (Super Admin controlled) */
  dataRegion: string;
  dataRegionName: string;
  dataRegionInfrastructureReady: boolean;
  plan: string;
  planName: string;
  subscriptionStatus: string;
  status: string;
  aiProfileCode: string;
}

export interface Subscription {
  id: string;
  tenantId: string;
  tenant: string;
  plan: PlanTier;
  seats: number;
  botLimit: number;
  minutesIncluded: number;
  minutesUsed: number;
  renewsAt: string;
  status: "active" | "past_due" | "cancelled" | "trial";
  mrr: number;
}

export interface Invoice {
  id: string;
  tenantId: string;
  tenant: string;
  period: string;
  amount: number;
  status: "paid" | "open" | "past_due" | "void";
  issuedAt: string;
}

export interface BillingTenantUsage {
  tenantId: string;
  tenant: string;
  /** null while the tenant has no subscription. */
  plan: string | null;
  subscriptionStatus: Subscription["status"] | null;
  mrrUsd: number;
  minutesIncluded: number | null;
  calls: number;
  minutes: number;
  costUsd: number;
}

/** Recurring revenue, invoice totals and this month's usage (India days). */
export interface BillingSummary {
  period: { from: string; to: string };
  mrrUsd: number;
  activeSubscriptions: number;
  invoices: Record<Invoice["status"], { count: number; amountUsd: number }>;
  tenants: BillingTenantUsage[];
  costUsd: number;
}

/* ---------- VoiceBots ---------- */

export interface VoiceBot {
  id: string;
  tenantId: string;
  name: string;
  useCase: string;
  description: string;
  languages: string[];
  status: BotStatus;
  version: string;
  liveVersion?: string;
  owner: string;
  health: Severity;
  containment: number; // % resolved without human
  callsToday: number;
  callsMonth: number;
  /** Null when the viewer's role lacks the costs.view permission. */
  avgCostPerCall: number | null;
  csat: number;
  channels: ChannelType[];
  voiceId?: string;
  /** Explicit bot-level guardrail profile id; "" → inherits the tenant default. */
  guardrailProfileId: string;
  updatedAt: string;
  publishedAt?: string;
  readiness: ReadinessItem[];
}

export interface ReadinessItem {
  id: string;
  label: string;
  done: boolean;
  studioTab: string; // deep link target
}

/* ---------- Knowledge ---------- */

export type KnowledgeType = "document" | "url" | "faq" | "connector";
export type IndexStatus = "indexed" | "indexing" | "failed" | "pending" | "stale";

export interface KnowledgeSource {
  id: string;
  tenantId?: string | null;
  botId?: string;
  scope: "bot" | "tenant" | "global";
  type: KnowledgeType;
  name: string;
  detail: string; // filename, url, connector name
  status: IndexStatus;
  chunks: number;
  sizeKb: number;
  lastSync: string;
  quality: number; // 0-100 index health
  usage30d: number; // retrieval hits
  createdAt?: string | null;
  updatedAt?: string | null;
}

export interface KnowledgeGap {
  id: string;
  question: string;
  frequency: number;
  lastAsked: string;
  suggestedSource: string;
}

/** Complete Knowledge Base detail (admin/tenant View action). */
export interface KnowledgeDetail {
  id: string;
  name: string;
  description: string;
  type: KnowledgeType;
  scope: string;
  status: IndexStatus;
  tenantId: string | null;
  tenantName: string | null;
  botId: string | null;
  botName: string | null;
  chunks: number;
  sizeKb: number;
  quality: number;
  usage30d: number;
  lastSync: string | null;
  createdAt: string | null;
  updatedAt: string | null;
  createdBy: string | null;
  stats: {
    documentCount: number;
    readyDocuments: number;
    failedDocuments: number;
    activeChunks: number;
    embeddedChunks: number;
    embeddingModels: string[];
    lastError: string | null;
  };
  documents: DocumentStatus[];
}

/* ---------- Knowledge documents (ingestion pipeline) ---------- */

export type DocumentState = "pending" | "processing" | "ready" | "failed" | "cancelled" | "archived";

export interface DocumentStatus {
  documentId: string;
  kbId: string;
  fileName: string;
  status: DocumentState;
  stage: string;
  progress: number; // 0-100
  attempts: number;
  failureReason: string | null;
  chunkCount: number;
  pageCount: number;
  queuedAt: string | null;
  startedAt: string | null;
  finishedAt: string | null;
}

export interface DocumentUploadResult {
  documentId: string;
  jobId: string;
  kbId: string;
  duplicate: boolean;
  status: string;
}

export interface SearchTestSource {
  kbId: string;
  documentId: string;
  chunkId: string;
  chunkIndex: number;
  pageNumber: number | null;
  section: string | null;
  rank: number | null;
  score: number; // final fused score, normalized to 0..1
  vectorScore: number | null;
  keywordScore: number | null; // raw BM25 (ts_rank_cd)
  rerankScore: number | null;
  passedGate: boolean;
  text: string;
  documentName: string | null;
  meta: Record<string, unknown> | null;
}

/** Stage counts/timings from the retrieval pipeline (test console). */
export interface SearchDiagnostics {
  kbCount: number;
  queryLength: number;
  embedder?: string;
  embedError?: string | null;
  fusionMethod?: string;
  semanticWeight?: number;
  bm25Weight?: number;
  minScore?: number;
  minKeywordRank?: number;
  denseCandidates: number;
  keywordCandidates: number;
  mergedCandidates: number;
  afterDedupe?: number;
  afterGate?: number;
  reranked?: number;
  returned: number;
  timingsMs?: Record<string, number>;
  zeroResultReason: string | null;
}

export interface SearchTestResult {
  usedKnowledgeBase: boolean;
  answerable: boolean;
  confidence: number;
  query: string;
  kbIds: string[];
  durationMs: number;
  skippedReason: string | null;
  diagnostics: SearchDiagnostics | null;
  sources: SearchTestSource[];
}

/* ---------- Knowledge Chunk Review (Super Admin) ---------- */

export interface ChunkWarnings {
  shortChunk: boolean;
  emptyChunk: boolean;
  missingPage: boolean;
  missingSection: boolean;
  ocr: boolean;
  table: boolean;
  fromImage: boolean;
  promptInjection: boolean;
  flaggedForReview: boolean;
}

export interface ReviewDocument {
  documentId: string;
  tenantId: string | null;
  tenantName: string | null;
  tenantCode: string | null;
  kbId: string;
  kbName: string | null;
  fileName: string;
  fileExt: string;
  fileType: string;
  mimeType: string;
  sizeBytes: number;
  docType: string | null;
  language: string | null;
  status: DocumentState;
  uploadStatus: string;
  ingestionStatus: string;
  ingestionStage: string | null;
  ingestionProgress: number;
  attempts: number;
  failureReason: string | null;
  pageCount: number;
  chunkCount: number;
  embeddingModel: string | null;
  embeddingDimension: number | null;
  isDeleted: boolean;
  uploadedBy: string | null;
  uploadedByName: string | null;
  uploadedAt: string | null;
  processingCompletedAt: string | null;
  updatedAt: string | null;
}

export interface DocumentQuality {
  totalChunks: number;
  activeChunks: number;
  archivedChunks: number;
  minTokens: number | null;
  maxTokens: number | null;
  avgTokens: number | null;
  chunksMissingPage: number;
  chunksMissingSection: number;
  shortChunks: number;
  ocrChunks: number;
  tableChunks: number;
  promptInjectionChunks: number;
  flaggedChunks: number;
}

export interface ReviewDocumentDetail extends ReviewDocument {
  quality: DocumentQuality;
  hasOriginalFile: boolean;
}

export interface ReviewChunk {
  chunkId: string;
  documentId: string;
  kbId: string;
  kbName: string | null;
  tenantId: string | null;
  chunkIndex: number;
  pageNumber: number | null;
  section: string | null;
  topic: string | null;
  chunkType: string | null;
  language: string | null;
  keywords: string[];
  tokenCount: number | null;
  charCount: number;
  status: "active" | "archived";
  contentPreview: string;
  content: string;
  hasMetadata: boolean;
  embeddingModel: string | null;
  embeddingDimension: number | null;
  embeddingGenerated: boolean;
  createdAt: string | null;
  updatedAt: string | null;
  warnings: ChunkWarnings;
}

export interface ChunkNeighbor {
  chunkId: string;
  chunkIndex: number;
  pageNumber: number | null;
  section: string | null;
  content: string;
  status: string;
}

export interface ChunkQuality extends ChunkWarnings {
  tokenCount: number | null;
  charCount: number;
  overlapWithPrevChars: number;
  duplicate: boolean;
  duplicateCount: number;
  piiKinds: string[];
  pii: boolean;
  promptInjectionPatterns: string[];
  reviewFlag: { flagged?: boolean; reason?: string | null; by?: string | null } | null;
}

export interface ReviewChunkDetail extends ReviewChunk {
  metadata: Record<string, unknown>;
  contentHash: string;
  /** Ownership context for the detail drawer. */
  tenantName: string | null;
  fileName: string | null;
  quality: ChunkQuality;
  prev: ChunkNeighbor | null;
  current: ChunkNeighbor;
  next: ChunkNeighbor | null;
}

export interface ReviewKnowledgeBase {
  id: string;
  name: string;
  tenantId: string | null;
  scope: string;
  status: string;
  chunks: number;
}

export interface ReviewFacets {
  tenants: { id: string; name: string; code: string | null }[];
  fileTypes: string[];
  languages: string[];
  uploadStatuses: string[];
  ingestionStatuses: string[];
  chunkStatuses: string[];
}

export interface RetrievalTestHit {
  rank: number;
  chunkId: string;
  documentId: string;
  documentName: string | null;
  kbId: string;
  pageNumber: number | null;
  section: string | null;
  score: number;
  vectorScore: number;
  keywordScore: number | null;
  passedThreshold: boolean;
  text: string;
}

export interface RetrievalTestResult {
  query: string;
  kbIds: string[];
  tenantId: string | null;
  topK: number;
  threshold: number;
  confidence: number;
  answerable: boolean;
  durationMs: number;
  results: RetrievalTestHit[];
}

/* ---------- Prompts ---------- */

export type PromptType = "system" | "greeting" | "fallback" | "escalation" | "closing" | "reprompt" | "hold";
export type ApprovalState = "draft" | "pending_approval" | "approved" | "rejected" | "published" | "archived";

export interface PromptVariant {
  language: string;
  content: string;
}

/* Structured prompt configuration — compiled deterministically on the backend. */
export interface StructuredPromptConfig {
  identity?: { botName?: string; organizationName?: string; role?: string; sector?: string; responsibility?: string; allowedScope?: string };
  conversationStart?: { initialGreeting?: string; inboundGreeting?: string; outboundGreeting?: string; afterHoursGreeting?: string; recordingConsent?: string; languageSelection?: string; identityVerification?: string; reasonForCall?: boolean };
  behavior?: { tone?: string; formality?: string; style?: string; responseLength?: string; empathy?: string; confirmBeforeActions?: boolean; useCustomerName?: boolean; pronunciation?: string; numberReading?: string; dateReading?: string; currencyReading?: string };
  knowledge?: { useKb?: boolean; whenToUse?: string; noAnswerBehavior?: string; citeSources?: boolean; confidenceThreshold?: number; askClarification?: boolean; transferOnNoAnswer?: boolean };
  tools?: { allowedTools?: string[]; rules?: { tool: string; when?: string; requiredInfo?: string; confirmBefore?: boolean; onSuccess?: string; onFailure?: string; stateChanging?: boolean }[] };
  recovery?: { firstClarification?: string; secondClarification?: string; maxClarificationAttempts?: number; repeatRequest?: string; rephraseStrategy?: string; fallbackMessage?: string; handoffThreshold?: number; silenceRetryCount?: number; lowSttConfidenceBehavior?: string };
  safety?: { disallowed?: string[]; piiMasking?: boolean; authenticationRules?: string; financialAdvice?: boolean; medicalAdvice?: boolean; legalAdvice?: boolean; neverReveal?: string; escalationConditions?: string };
  handoff?: { onExplicitRequest?: boolean; onRepeatedConfusion?: boolean; onNegativeSentiment?: boolean; onHighRisk?: boolean; onFailedVerification?: boolean; onFailedApi?: boolean; onNoKbAnswer?: boolean; onComplaint?: boolean; workingHoursBehavior?: string; queueUnavailableBehavior?: string };
  closing?: { confirmResolution?: boolean; summarizeActions?: boolean; mentionReference?: boolean; askAnythingElse?: boolean; closingMessage?: string; surveyInvitation?: string; hangupDelaySeconds?: number; unresolvedClosing?: string; transferredClosing?: string };
  special?: Record<string, string>;
  advanced?: { instructions?: string };
}

export interface PromptVersion {
  version: number;
  editedBy: string;
  editedAt: string;
  note: string;
  variants: PromptVariant[];
  promptMode: "structured" | "full";
  structuredConfig?: StructuredPromptConfig | null;
  fullPrompt?: string | null;
  compiledPrompt?: string | null;
  modelCompatibility?: string[];
}

export interface Prompt {
  id: string;
  botId: string;
  type: PromptType;
  name: string;
  description?: string;
  variables: string[];
  state: ApprovalState;
  activeVersion: number;
  publishedVersion?: number | null;
  approvedBy?: string | null;
  approvedAt?: string | null;
  publishedAt?: string | null;
  versions: PromptVersion[];
}

export interface PromptCompileResult {
  compiled: string;
  valid: boolean;
  errors: { field: string; message: string }[];
  characterCount: number;
  tokenEstimate: number;
  variables?: string[];
  /** Present only when a testContext was sent and the compile was valid. */
  render?: PromptRenderResult;
}

/* A compiled prompt rendered against sample runtime-context values. */
export interface PromptRenderResult {
  rendered: string;
  variables: string[];
  missing: string[];
  unusedTestKeys: string[];
  promptVersion?: number;
  promptMode?: string;
}

export interface PromptTestResult {
  promptVersion: number;
  language: string;
  route: string;
  matchedIntent: string | null;
  intentConfidence: number;
  usedKnowledgeBase: boolean;
  sources: { documentName: string; score: number; text: string }[];
  response: string;
  latencyMs: number;
  tokens: { input: number; output: number };
  provider: string;
  error: string | null;
}

/* ---------- Runtime context (per-bot user details) ---------- */

export type RuntimeContextFieldType =
  "string" | "number" | "integer" | "boolean" | "date" | "object" | "array";

/**
 * Where live calls get their user details: the User Details API, the saved
 * test data, or the telephony webhook's per-call `variables` (then the test
 * data only fills sessions that carry no variables, and a field the dialer
 * leaves out stays unknown).
 */
export type RuntimeContextSourceMode = "api" | "manual" | "dialer";

export interface RuntimeContextField {
  key: string;
  label?: string;
  type: RuntimeContextFieldType;
  required?: boolean;
  sensitive?: boolean;
  /** Trailing characters left visible when a sensitive value is masked. */
  maskKeep?: number;
  /**
   * The dialer may supply this field per call (telephony webhook `variables`).
   * A non-blank value then wins over the API / test payload for this field;
   * when every declared field is covered this way the User Details API is skipped.
   * Not needed in the `dialer` source mode, where every field is dialer-supplied.
   */
  sessionOverride?: boolean;
  description?: string;
  example?: string;
}

export interface RuntimeContextConfig {
  id: string | null;
  botId: string;
  name: string;
  sourceMode: RuntimeContextSourceMode;
  apiConnectionId: string | null;
  responsePath: string | null;
  fields: RuntimeContextField[];
  allowAdditional: boolean;
  testPayload: Record<string, unknown> | null;
  missingValuePolicy: string | null;
  domainPolicy: "generic" | "collections";
  /** How a reply to the identity question counts; null = the domain
   *  policy's default (strict for collections, standard otherwise). */
  identityConfirmationMode?: IdentityConfirmationMode | null;
  status: string;
  configured: boolean;
}

export type IdentityConfirmationMode = "standard" | "strict";

/** One effective context value with provenance — sensitive values arrive masked. */
export interface RuntimeContextValue {
  key: string;
  value: unknown;
  source: string;
  sensitive: boolean;
}

export interface RuntimeContextValidateResult {
  valid: boolean;
  errors: { field: string; message: string }[];
  effective: RuntimeContextValue[];
  missingRequired: string[];
  declaredMissing: string[];
  promptSection: string;
}

export interface RuntimeContextRecord {
  id: string;
  botId: string;
  customerRef: string | null;
  phoneMasked: string | null;
  data: Record<string, unknown>;
  callState: Record<string, unknown>;
  updatedAt: string | null;
}

/* One simulated runtime turn — the full trace the Testing Studio renders.
   Loosely typed where the backend is loose (entities, tool payloads). */
export interface SimulateTrace {
  rawTranscript: string;
  isFinal: boolean;
  interrupted: boolean;
  botVersion: string;
  finalTranscript: string | null;
  heldForFinal?: boolean;
  note?: string;
  runtimeContext?: {
    values: RuntimeContextValue[];
    errors: { field: string; message: string }[];
    missingRequired: string[];
    domainPolicy: string;
  };
  promptId?: string | null;
  promptVersion?: number | null;
  promptMode?: string | null;
  promptState?: string | null;
  voiceIdentity?: { name: string; gender: string };
  renderedPrompt?: string;
  route?: string | null;
  action?: string | null;
  intent?: {
    intent: string | null;
    signal: string | null;
    confidence: number;
    entities: Record<string, unknown>;
    requires_tool: boolean;
    tool: string | null;
    interrupts_flow: boolean;
    below_threshold: boolean;
    source: string;
    latency_ms: number;
  };
  signal?: string | null;
  routerDecision?: { route: string; reason: string; confidence: number };
  policy?: {
    phase: string;
    blockers: string[];
    forceLlm: boolean;
    handoff: boolean;
    closeAfterReply: boolean;
    disposition: string | null;
  };
  tool?: {
    request: Record<string, unknown>;
    response: unknown;
    ok: boolean;
    status: number | null;
    error: string | null;
    mocked: boolean;
    latencyMs: number | null;
  } | null;
  workflow?: {
    name: string;
    status: string;
    nodeTrace: string[];
    slots: Record<string, unknown>;
    offScript?: boolean;
    done: boolean;
  } | null;
  response?: string | null;
  language?: string;
  sessionId?: string;
  provider?: string;
  latencyMs: number;
  paymentVerification?: string | null;
  dispositionAfterTurn?: string | null;
}

/* ---------- Voice ---------- */

export interface VoiceCloneSampleMeta {
  fileName: string;
  sizeBytes: number;
  sourceType?: "live_recording" | "file_upload";
  durationSec?: number | null;
  audioId?: string;
}

export interface VoiceCloneMetadata {
  kind?: string;
  requiresVerification?: boolean;
  removeBackgroundNoise?: boolean;
  samples?: VoiceCloneSampleMeta[];
}

/** A stored source-audio sample a cloned voice was built from. */
export interface VoiceCloneSourceAudio {
  id: string;
  voiceId: string;
  originalFilename: string;
  mimeType: string;
  sizeBytes: number;
  durationSec: number | null;
  sourceType: "live_recording" | "file_upload";
  provider: string;
  providerVoiceId: string;
  status: string;
  createdBy?: string | null;
  createdAt?: string | null;
  /** Authenticated playback endpoint (fetch with the JWT, play as blob). */
  url: string;
}

/** Provider-specific clone option rendered dynamically by the Clone Voice UI. */
export interface VoiceCloneParamSpec {
  name: string;
  type: "string" | "boolean";
  label: string;
  help?: string;
  maxLength?: number;
  default?: string | boolean;
  optional?: boolean;
}

export interface VoiceCloneProviderInfo {
  code: string;
  name: string;
  supportsCloning: boolean;
  hasCredentials: boolean;
  cloneParams: VoiceCloneParamSpec[];
  /** Set when cloning is unavailable (e.g. Sarvam has no public cloning API). */
  reason: string | null;
}

export interface VoiceCloneRecordingConfig {
  minSeconds: number;
  recommendedMinSeconds: number;
  recommendedMaxSeconds: number;
  maxSeconds: number;
}

export interface VoiceCloneConfig {
  providers: VoiceCloneProviderInfo[];
  allowedExtensions: string[];
  accept: string;
  maxFiles: number;
  maxFileMb: number;
  maxTotalMb: number;
  recording?: VoiceCloneRecordingConfig;
}

export interface VoiceProfile {
  id: string;
  tenantId?: string | null;
  source?: "platform" | "cloned";
  cloneMetadata?: VoiceCloneMetadata;
  name: string;
  gender: "female" | "male" | "neutral";
  languages: string[];
  locale?: string;
  accent: string;
  styles: string[];
  description?: string;
  latencyMs: number;
  premium: boolean;
  sample: string; // sample sentence
  provider?: string;
  providerVoiceId?: string;
  speakingRate?: number;
  pitch?: number;
  isDefault?: boolean;
  status?: string;
  modelCodes?: string[];
  providerSettings?: Record<string, unknown>;
  usageCount?: number;
  updatedAt?: string;
  /** Stored source samples (cloned voices only; empty for clones created
   *  before source-audio retention). */
  sourceAudio?: VoiceCloneSourceAudio[];
}

export interface VoiceTuning {
  speed: number; // 0.5–2
  pauseMs: number;
  empathy: number; // 0–100
  energy: number; // 0–100
}

/* ---------- Pronunciation dictionaries (Sarvam dict_id) ---------- */

/** Word → "speak as" mappings keyed by platform locale code. */
export type PronunciationMap = Record<string, Record<string, string>>;

export interface PronunciationDictionary {
  id: string;
  provider: string;
  /** Provider-assigned id (e.g. "p_5cb7faa6") — the value stored as dict_id. */
  dictId: string;
  name: string;
  description: string | null;
  languageWordCounts: Record<string, number>;
  createdAt: string | null;
  updatedAt: string | null;
  /** Present on the detail endpoint only — live provider mappings. */
  pronunciations?: PronunciationMap;
}

/* ---------- Intents & Entities ---------- */

export interface Intent {
  id: string;
  botId: string;
  name: string;
  code?: string;
  category?: string;
  description: string;
  samples: string[];
  /** Training phrases per language code; `und` holds phrases with no assigned
      language. `samples` is always the union of these lists. */
  samplesByLanguage?: Record<string, string[]>;
  languages?: string[];
  confidenceThreshold: number;
  avgConfidence30d: number;
  /** Workflow / handover target. `answer` marks a workflow answer intent: it
      never routes a call, workflow branches reference it by its code. */
  route: string;
  entities: string[];
  optionalEntities?: string[];
  workflowId?: string | null;
  apiConnectionId?: string | null;
  kbIds?: string[];
  priority?: number;
  fallbackBehavior?: string;
  handoffEnabled?: boolean;
  status: "active" | "needs_samples" | "disabled" | "archived";
  version: number;
  testPass: number;
  testTotal: number;
  updatedAt?: string;
}

/* Intent import / export (JSON package or CSV, one row per phrase). */
export type IntentFileFormat = "json" | "csv";
export type IntentDuplicateMode = "skip" | "update";
export type IntentImportAction = "create" | "update" | "skip" | "error";

export interface IntentReference {
  id: string | null;
  name: string | null;
}

export interface IntentExportEntry {
  code: string;
  name: string;
  category: string;
  description: string;
  samplesByLanguage: Record<string, string[]>;
  languages: string[];
  confidenceThreshold: number;
  route: string;
  workflow: IntentReference | null;
  routeWorkflow: IntentReference | null;
  apiConnection: IntentReference | null;
  knowledgeBases: IntentReference[];
  entities: string[];
  optionalEntities: string[];
  priority: number;
  fallbackBehavior: string;
  handoffEnabled: boolean;
  status: string;
}

export interface IntentExportPackage {
  format: "echosphere.intents";
  version: number;
  exportedAt: string;
  bot: { id: string; name: string };
  intents: IntentExportEntry[];
}

export interface IntentImportIssue {
  field: string;
  message: string;
}

export interface IntentImportPreviewItem {
  index: number;
  /** First line of the intent in a CSV file. */
  line: number | null;
  code: string;
  name: string;
  action: IntentImportAction;
  reason: string;
  existing: { id: string; name: string; code: string } | null;
  restoresArchived: boolean;
  phraseCount: number;
  phrasesByLanguage: Record<string, number>;
  intent: Record<string, unknown>;
  errors: IntentImportIssue[];
  warnings: IntentImportIssue[];
}

export interface IntentImportPreview {
  format: IntentFileFormat;
  duplicates: IntentDuplicateMode;
  totals: {
    intents: number; phrases: number; create: number; update: number;
    skip: number; error: number; warnings: number;
  };
  fileWarnings: string[];
  items: IntentImportPreviewItem[];
}

export interface IntentImportResultRow {
  index: number;
  line: number | null;
  code: string;
  name: string;
  id?: string;
  reason?: string;
  errors?: IntentImportIssue[];
  warnings: IntentImportIssue[];
}

export interface IntentImportResult {
  format: IntentFileFormat;
  duplicates: IntentDuplicateMode;
  totals: { created: number; updated: number; skipped: number; failed: number };
  created: IntentImportResultRow[];
  updated: IntentImportResultRow[];
  skipped: IntentImportResultRow[];
  failed: IntentImportResultRow[];
  fileWarnings: string[];
}

export interface IntentTestResult {
  utterance: string;
  language: string;
  route: string;
  action: string | null;
  matchedIntent: string | null;
  confidence: number;
  reason: string;
  consideredKb: boolean;
  workflowId: string | null;
  apiConnectionId: string | null;
  fallbackBehavior: string;
  entities: EntityExtraction[];
}

export interface EntityExtraction {
  name: string;
  matched: boolean;
  value: string | null;
  maskedValue: string | null;
  sensitive: boolean;
  method: string;
}

export interface EntityDef {
  id: string;
  name: string;
  code?: string;
  description?: string;
  kind: "system" | "custom" | "regex" | "api";
  dataType?: string;
  languages?: string[];
  synonyms?: Record<string, string[]>;
  allowedValues?: string[];
  regexPattern?: string;
  validationRules?: Record<string, unknown>;
  normalizationRules?: Record<string, unknown>;
  maskingEnabled?: boolean;
  requireConfirmation?: boolean;
  retentionDays?: number | null;
  example: string;
  pii: boolean;
  status?: string;
  usedBy: string[];
  updatedAt?: string;
}

/* ---------- APIs ---------- */

export interface ApiConnection {
  id: string;
  botId?: string;
  name: string;
  description?: string;
  method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  url: string;
  authType: "none" | "api_key" | "oauth2" | "bearer" | "basic";
  secretRef?: string; // masked reference, never a raw secret
  headers?: Record<string, string>;
  queryParams?: Record<string, string>;
  pathParams?: Record<string, string>;
  bodyTemplate?: Record<string, unknown> | null;
  requestSchema?: Record<string, unknown> | null;
  responseSchema?: Record<string, unknown> | null;
  successCondition?: string;
  successMessage?: string;
  failureMessage?: string;
  errorMapping?: Record<string, string>;
  sensitiveMasks?: string[];
  allowedIntents?: string[];
  allowedWorkflows?: string[];
  isStateChanging?: boolean;
  requireConfirmation?: boolean;
  timeoutMs: number;
  retries: number;
  responseMapping: { from: string; to: string }[];
  status: "healthy" | "degraded" | "failing" | "untested" | "disabled";
  lastTestedAt?: string;
  lastLatencyMs?: number;
  version: number;
  updatedAt?: string;
}

export interface ApiTestResult {
  ok: boolean;
  latencyMs: number;
  status: number;
  contentType?: string;
  body: string;
  truncated?: boolean;
  error?: string | null;
  redirectedTo?: string | null;
  headersSent?: Record<string, string>;
  userMessage?: string | null;
}

/* ---------- Master data (Platform Configuration) ---------- */

export interface MasterCommon {
  id: string | number;
  status: string;
  usageCount: number;
  createdAt: string;
  updatedAt: string;
  createdBy: string;
  updatedBy: string;
}

export interface IndustryMaster extends MasterCommon {
  code: string;
  name: string;
  description: string;
  icon: string;
  sortOrder: number;
  /** Recommended default guardrail profile — a suggestion, never a lock. */
  defaultGuardrailProfileId: string | null;
}

export interface CountryMaster extends MasterCommon {
  id: number;
  name: string;
  iso2: string;
  iso3: string;
  region: "Asia";
  sortOrder: number;
}

export interface DataRegionMaster extends MasterCommon {
  code: string;
  name: string;
  description: string;
  countryId: number | null;
  countryCode: string;
  countryIso2: string;
  countryIso3: string;
  country: string;
  region: string;
  cloudProvider: string;
  storageRegion: string;
  databaseRegion: string;
  recordingRegion: string;
  transcriptRegion: string;
  infrastructureReady: boolean;
  sortOrder: number;
}

export interface PlanMaster extends MasterCommon {
  code: string;
  name: string;
  description: string;
  priceMonthly: number;
  priceAnnual: number;
  currency: string;
  botLimit: number;
  minutesIncluded: number;
  seatsIncluded: number;
  kbLimit: number;
  storageGbIncluded: number;
  languagesIncluded: number;
  concurrentCallLimit: number;
  monthlyCallLimit: number;
  monthlyTokenLimit: number;
  monthlyEmbeddingLimit: number;
  recordingRetentionDays: number;
  transcriptRetentionDays: number;
  analyticsRetentionDays: number;
  features: unknown;
  overageRates: Record<string, number>;
  isPublic: boolean;
  isRecommended: boolean;
  sortOrder: number;
}

export interface AiProfileMaster extends MasterCommon {
  code: string;
  name: string;
  description: string;
  sttProvider: string | null;
  sttModel: string | null;
  llmProvider: string | null;
  llmModel: string | null;
  ttsProvider: string | null;
  ttsModel: string | null;
  defaultVoice: string | null;
  embeddingProvider: string | null;
  embeddingModel: string | null;
  embeddingDimension: number | null;
  rerankingModel: string | null;
  retrievalTopK: number;
  retrievalThreshold: number;
  temperature: number;
  maxOutputTokens: number;
  responseTimeoutMs: number;
  fallbackProviders: unknown[];
  costCategory: string;
  sortOrder: number;
}

export interface ProviderMaster extends MasterCommon {
  kind: "voice" | "stt" | "tts" | "llm" | "embedding";
  code: string;
  name: string;
  description: string;
  website: string;
  requiresApiKey: boolean;
  secretRef: string | null;
  config: Record<string, unknown>;
  sortOrder: number;
}

export interface ProviderModelMaster extends MasterCommon {
  code: string;
  name: string;
  displayName: string;
  description?: string | null;
  providerCode: string;
  capability: VoiceCapability;
  languages: string[];
  codecs: string[];
  sampleRates: number[];
  streaming: boolean;
  paramsSchema: Record<string, ParamSpec>;
  isDefault: boolean;
  sortOrder: number;
}

export interface CurrencyMaster extends MasterCommon {
  code: string;
  name: string;
  symbol: string;
  decimalPlaces: number;
  isBase: boolean;
  sortOrder: number;
}

export interface ExchangeRateMaster extends MasterCommon {
  name: string; // "USD → INR"
  baseCode: string;
  targetCode: string;
  /** Decimal string — preserves the full Numeric(18,8) precision. */
  rate: string;
  effectiveFrom: string | null;
  source: string;
  sortOrder: number;
}

export interface ProviderPricingMaster extends MasterCommon {
  name: string;
  providerCode: string;
  capability: string;
  modelCode: string;
  component: string;
  unit: string;
  /** Decimal string — preserves the full Numeric(18,10) precision. */
  unitPrice: string;
  currencyCode: string;
  effectiveFrom: string | null;
  sortOrder: number;
}

export interface LanguageMaster {
  id: string;
  code: string;
  name: string;
  nativeName: string | null;
  isoCode: string;
  script: string;
  direction: "ltr" | "rtl";
  providerSupport: { stt?: string[]; tts?: string[]; llm?: string[] };
  isDefault: boolean;
  enabled: boolean;
  sortOrder: number;
  usageCount: number;
  updatedAt: string;
}

export interface OnboardingOptions {
  industries: { code: string; name: string; icon: string; defaultGuardrailProfileId: string }[];
  dataRegions: { code: string; name: string; infrastructureReady: boolean }[];
  plans: { code: string; name: string; description: string; priceMonthly: number; minutesIncluded: number; botLimit: number; seatsIncluded: number; isRecommended: boolean }[];
  aiProfiles: { code: string; name: string; description: string; costCategory: string }[];
  languages: { code: string; name: string; nativeName: string; direction: string }[];
  guardrailProfiles: { id: string; code: string; name: string; description: string }[];
}

export interface UploadConfig {
  allowedExtensions: string[];
  maxFileMb: number;
  accept: string;
}

/* ---------- Workflows ---------- */

export type NodeKind =
  | "start"
  | "message"
  | "ask"
  | "intent"
  | "condition"
  | "api"
  | "knowledge"
  | "handover"
  | "end";

/** Per-kind execution settings interpreted by the runtime workflow engine:
    message/end/handover `text`; ask `question`/`variable`/`entityType`;
    intent `prompt`; condition `variable`/`operator`/`value`; api `name`/
    `onFailure`; knowledge `query`/`fallbackText`. */
export type WorkflowNodeConfig = Record<string, unknown>;

export interface WorkflowNode {
  id: string;
  kind: NodeKind;
  label: string;
  sub?: string;
  x: number;
  y: number;
  config?: WorkflowNodeConfig;
}

export interface WorkflowEdge {
  id: string;
  from: string;
  to: string;
  label?: string;
  /** Codes of this bot's intents whose phrases, in every language they have
      them in, also count as match words of this branch. */
  intents?: string[];
}

export interface Workflow {
  id: string;
  botId: string;
  name: string;
  version: number;
  status: ApprovalState;
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
  issues: { nodeId: string; level: "warning" | "error"; message: string }[];
  updatedAt: string;
  updatedBy: string;
}

/* ---------- Channels ---------- */

export type ChannelType = "voice" | "whatsapp" | "web" | "mobile" | "sms";

export interface ChannelTestCheck {
  name: string;
  ok: boolean;
  message: string;
}

/** What the channel routes to (resolved server-side from the bot). */
export interface ChannelBinding {
  tenantId: string;
  botId: string;
  botName: string;
  botStatus: string;
  publishedVersion: string | null;
  systemPromptPublished: boolean;
  knowledgeBases: number;
  language: string;
  voiceId: string | null;
  sttProvider: string;
  ttsProvider: string;
  llmProvider: string;
}

/** Provider-specific fields; secret fields hold env: references, never raw secrets. */
export type ChannelProviderConfig = Record<string, string | string[] | number | undefined>;

export interface ChannelConfig {
  id: string | null; // null until the slot is configured
  type: ChannelType;
  botId: string;
  status: "live" | "configured" | "testing" | "failed" | "not_configured";
  enabled: boolean;
  detail: string; // server-derived summary (number, origin, sender id…)
  workflow: string;
  lastTest?: { at: string; ok: boolean; message: string; checks?: ChannelTestCheck[] } | null;
  config: ChannelProviderConfig | null;
  updatedAt?: string | null;
  binding?: ChannelBinding | null;
}

/* ---------- Testing ---------- */

export interface TraceStep {
  turn: number;
  speaker: "user" | "bot";
  text: string;
  intent?: string;
  confidence?: number;
  /** Runtime routing decision for this turn (workflow/knowledge/chat/…). */
  route?: string;
  /** Saved-workflow execution detail (from the runtime engine). */
  workflowName?: string;
  workflowNodes?: string[];
  workflowSlots?: Record<string, unknown>;
  workflowDone?: boolean;
  chunksUsed?: string[];
  apiCalls?: { name: string; ms: number; ok: boolean }[];
  promptVersion?: string;
  latencyMs?: number;
  costUsd?: number;
  /** Wall-clock time of the turn (ISO, up to microsecond precision). */
  at?: string;
  /** Detected speech onset; separate from the displayed accepted/final time. */
  audioStartedAt?: string;
  /** Previous bot audio end when caller speech onset was not captured. */
  playbackAt?: string;
}

export interface TestScenario {
  id: string;
  botId: string;
  name: string;
  suite: string;
  steps: number;
  lastRun?: { at: string; pass: boolean; failedStep?: number; reason?: string };
}

/* ---------- Releases / Publish ---------- */

export interface ChecklistItem {
  id: string;
  label: string;
  ok: boolean;
  detail?: string;
}

export interface Release {
  id: string;
  botId: string;
  version: string;
  stage: ReleaseStage;
  notes: string;
  requestedBy: string;
  approvedBy?: string;
  scheduledFor?: string;
  publishedAt?: string;
  checklist: ChecklistItem[];
  diff: { area: string; change: string; kind: "added" | "changed" | "removed" }[];
}

/* ---------- Conversations ---------- */

export type SentimentLabel = "positive" | "neutral" | "negative";

export interface Conversation {
  id: string;
  /** The telephony provider's own call id (webhook callId / CallSid); null for
      browser sessions and for calls recorded before it was stored. */
  callId?: string | null;
  botId: string;
  bot: string;
  channel: ChannelType;
  caller: string; // masked
  startedAt: string;
  durationSec: number;
  sentiment: SentimentLabel;
  intents: string[];
  contained: boolean;
  escalationReason?: string;
  csat?: number;
  /** Authoritative metered total in the base currency (USD), computed by the
      backend from this call's usage events. The same value backs the list row,
      the recording row and the breakdown — clients never recompute it.
      Null when the viewer's role lacks the costs.view permission. */
  costUsd: number | null;
  /** costUsd as a per-minute rate over the call's stored duration, derived by
      the backend. Null when the call has no duration (never connected). */
  costPerMinuteUsd?: number | null;
  language: string;
  qaScore?: number;
  flagged: boolean;
  /** Call outcome captured by the runtime conversation policy
      (promise_to_pay, payment_claimed, wrong_number, account_disputed,
      callback_requested, complaint_recorded, escalated, no_commitment…). */
  disposition?: string | null;
  transcript: TraceStep[];
  /** Present (non-null) only when the call's audio file is available. */
  recording?: ConversationRecording | null;
  /** Auditable per-component costing; detail endpoint only. */
  cost?: ConversationCost | null;
  /** Post-call AI intelligence (summary / outcome / Next Best Action);
      detail endpoint only, null while nothing has been generated. */
  summary?: ConversationAiSummary | null;
  /** Actual per-call STT/TTS character counters and ratio over call duration. */
  characterUsage?: ConversationCharacterUsage | null;
  /** The transfer to a person this call asked for and how it ended; detail
      endpoint only, null when no transfer was asked for. */
  transfer?: ConversationTransfer | null;
}

/** A transfer that was asked for is not a transfer an agent answered:
    `connected` is true only when the telephony side reported the bridge,
    false when it reported that no agent was reached, null when it reported
    nothing (see `label` and `reasonLabel`). */
export interface ConversationTransfer {
  requested: true;
  outcome: string;
  label: string;
  connected: boolean | null;
  reason: string | null;
  reasonLabel: string | null;
  hangupCause: string | null;
  endedBy: string | null;
  inProgress: boolean;
  updatedAt: string | null;
}

export interface ConversationCharacterUsage {
  sttInputCharacters: number;
  ttsOutputCharacters: number;
  sttInputCharactersPerMin: number | null;
  ttsOutputCharactersPerMin: number | null;
}

export interface ConversationCommitment {
  type?: string | null;
  description?: string | null;
  amount?: number | null;
  currency?: string | null;
  /** Absolute ISO date resolved from the customer's spoken expression. */
  dueDate?: string | null;
  status?: string | null;
}

export interface ConversationNextBestAction {
  action?: string | null;
  reason?: string | null;
  priority?: string | null;
  recommendedAt?: string | null;
}

export interface ConversationAiSummary {
  /** queued | processing | completed | failed (failed carries a deterministic fallback). */
  status: string;
  callOutcome?: string | null;
  summary?: string | null;
  customerIntent?: string | null;
  customerSentiment?: string | null;
  customerCommitments: ConversationCommitment[];
  objections: string[];
  importantFacts: string[];
  resolvedItems: string[];
  unresolvedItems: string[];
  missingSlots: string[];
  /** Bot-configured structured summary (goal policy summaryFields): stable keys, null = not determined. */
  structuredFields?: Record<string, string | null>;
  /** Verbatim customer quotes supporting analyst-extracted fields. */
  structuredFieldEvidence?: Record<string, string>;
  /** Per-field provenance: "workflow" (guided-flow answer) or "analysis" (post-call analyst). */
  structuredFieldSources?: Record<string, string>;
  /** Display labels from goal policy summaryFields; keys without one are shown humanised. */
  structuredFieldLabels?: Record<string, string>;
  /** Display forms of normalized date/time fields ("20 Oct 2026", "05:00 PM IST"); the value stays machine-readable. */
  structuredFieldDisplay?: Record<string, string>;
  nextBestAction?: ConversationNextBestAction | null;
  followUpRequired: boolean;
  followUpAt?: string | null;
  confidence?: number | null;
  generatedAt?: string | null;
  error?: string | null;
}

/** One priced component of one usage event, as the backend costed it. */
export interface ConversationCostLine {
  capability: string;
  capabilityLabel: string;
  provider: string;
  model: string;
  voice?: string | null;
  component: string;
  componentLabel: string;
  /** Decimal strings — never parsed into a float for arithmetic. */
  quantity: string;
  unit: string;
  unitPrice: string;
  /** Currency the RATE is quoted in (Sarvam publishes INR rates). */
  rateCurrency: string;
  /** USD → rateCurrency rate applied when the cost was charged. */
  fxRate?: string | null;
  costUsd: string;
  priced: boolean;
  note?: string | null;
}

export interface ConversationCost {
  sessionId?: string | null;
  baseCurrency: string;
  totalUsd: string;
  displayCurrency: string;
  displayTotal?: string | null;
  /** Stored USD → displayCurrency rate used for the shown amount. */
  displayRate?: string | null;
  byCapability: Record<string, { label: string; costUsd: string }>;
  lines: ConversationCostLine[];
  /** "capability:provider:component" entries with usage but no configured price. */
  unpriced: string[];
  eventCount: number;
  highCost: boolean;
  highCostThresholdUsd: string;
  /** Cached conversation total, for comparison against the recomputed sum. */
  storedTotalUsd: string;
  /** False when the cached total and the recomputed sum disagree. */
  reconciled: boolean;
}

export interface ConversationRecording {
  url: string;
  mimeType: string;
  durationSec: number;
  sizeBytes: number;
  /** Wall-clock origin of the audio timeline; absent on legacy recordings. */
  startedAt?: string;
  timingSource?: "recording" | "session";
}

/* ---------- Monitoring, security, misc ---------- */

export interface PlatformAlert {
  id: string;
  severity: Severity | "info";
  title: string;
  source: string;
  time: string;
  status: "open" | "acknowledged" | "resolved";
  scope: "platform" | "ai" | "telephony" | "tenant";
  tenantId?: string | null;
  serviceKey?: string | null;
  acknowledgedBy?: string | null;
  acknowledgedByName?: string | null;
  acknowledgedAt?: string | null;
  resolvedBy?: string | null;
  resolvedByName?: string | null;
  resolvedAt?: string | null;
}

export interface AlertFilters {
  status?: PlatformAlert["status"];
  severity?: PlatformAlert["severity"];
  scope?: PlatformAlert["scope"];
  search?: string;
  tenantId?: string;
  dateFrom?: string;
  dateTo?: string;
  page?: number;
  pageSize?: number;
}

export interface AlertDetail extends PlatformAlert {
  historyCount?: number;
  historyTruncated?: boolean;
  history: {
    id: string; actor: string; action: string; time: string;
    previousValue?: Record<string, unknown> | null;
    newValue?: Record<string, unknown> | null;
    note?: string | null;
  }[];
}

export interface AuditEvent {
  id: string;
  actor: string;
  actorRole: Role | string;
  action: string;
  target: string;
  tenant?: string | null;
  time: string;
  ip: string;
  entityType?: string | null;
  entityId?: string | null;
}

export interface TeamMember {
  id: string;
  name: string;
  email: string;
  role: string;
  roleCode?: string;
  status: "active" | "invited" | "deactivated";
  lastActive: string;
  botsOwned: number;
  mfa?: boolean;
  tenantId?: string | null;
  tenantName?: string | null;
  lastLoginAt?: string | null;
}

export interface Integration {
  id: string;
  name: string;
  category: string;
  description: string;
  status: "connected" | "available" | "error";
  connectedAt?: string;
}

export interface ApprovedModel {
  id: string;
  name: string;
  provider: string;
  purpose: "conversation" | "embedding" | "classification" | "summarization";
  status: "approved" | "testing" | "deprecated";
  tenantsUsing: number;
  costPer1k: number;
  latencyP50: number;
}

export interface Guardrail {
  id: string;
  /** Stable machine key the runtime enforcement dispatches on. */
  code: string;
  name: string;
  category: string;
  description: string;
  enforcement: "block" | "flag" | "redact";
  enabled: boolean;
  /** Platform-mandatory: applies to every tenant, cannot be disabled. */
  isMandatory: boolean;
  triggers30d: number;
}

export interface GuardrailProfileSummary {
  id: string;
  code: string;
  name: string;
  status: string;
  version: number;
}

export interface GuardrailProfile {
  id: string;
  code: string;
  name: string;
  description: string;
  status: string;
  version: number;
  usageCount: number;
  guardrailIds: string[];
  guardrails: Guardrail[];
  createdAt: string;
  updatedAt: string;
  createdBy: string;
  updatedBy: string;
}

export interface EffectiveGuardrailRule {
  guardrailId: string;
  code: string;
  name: string;
  category: string;
  action: "block" | "flag" | "redact";
  mandatory: boolean;
}

export interface EffectiveGuardrails {
  tenantId: string;
  profile: GuardrailProfileSummary | null;
  rules: EffectiveGuardrailRule[];
  degraded: boolean;
}

export interface CompliancePolicySummary {
  code: string;
  version: number;
  name: string;
  regulator: string;
  jurisdiction: string;
  timezone: string;
  callingWindows: { days?: number[]; start: string; end: string }[];
}

export interface BotEffectiveGuardrails {
  botId: string;
  tenantId: string;
  /** True when the bot has no explicit profile and follows the tenant default. */
  inherited: boolean;
  profile: GuardrailProfileSummary | null;
  tenantDefaultProfile: GuardrailProfileSummary | null;
  rules: EffectiveGuardrailRule[];
  compliancePolicies: CompliancePolicySummary[];
  degraded: boolean;
}

export interface GuardrailTrigger {
  id: string;
  tenantId: string;
  botId: string;
  sessionId: string;
  guardrailId: string;
  guardrailCode: string;
  ruleName: string;
  action: "block" | "flag" | "redact" | "escalate";
  stage: "input" | "output" | "tool" | "transcript" | "log";
  detail: string;
  profileId: string;
  profileVersion: number | null;
  channel: string;
  createdAt: string;
}

export interface PhoneNumber {
  id: string;
  number: string;
  country: string;
  tenant?: string;
  bot?: string;
  provider: string;
  /** `reserved` = held for an archived bot: not routable, not claimable by anyone else. */
  status: "assigned" | "reserved" | "available" | "porting" | "error";
  /** Admin gate: inactive numbers keep existing routing but reject new assignments. */
  isActive: boolean;
  monthlyCost: number;
}

export interface HealthMetric {
  name: string;
  status: Severity;
  value: string;
  /** Host:port actually probed — surfaces a service bound somewhere else. */
  target: string;
  spark: number[];
  /** Monitoring tab this service belongs to ("platform" | "ai" | "telephony"). */
  group: string;
  /** Probe outcome, e.g. "http://127.0.0.1:9002/health → 200". */
  detail: string;
  key?: string;
  checkedAt?: string;
  latencyMs?: number | null;
  observations?: Record<string, unknown>;
  historyAvailable?: boolean;
  historyError?: string;
  historyWindowHours?: number;
  sampleCount?: number;
  knownSampleCount?: number;
  unknownSampleCount?: number;
  uptimePercent?: number | null;
  collectedAt?: string | null;
  history?: { time: string; status: Severity; latencyMs?: number | null }[];
}

/* ---------- Analytics series ---------- */

export interface SeriesPoint {
  t: string; // label (day, hour)
  [series: string]: string | number;
}

export interface AnalyticsBundle {
  kpis: Kpi[];
  callsSeries: SeriesPoint[]; // t, calls, contained
  containmentSeries: SeriesPoint[]; // t, rate
  sentimentSplit: { label: string; value: number }[];
  languageMix: { label: string; value: number }[];
  topIntents: { label: string; value: number; trend: number }[];
  knowledgeUsage: { label: string; value: number }[];
  costSeries: SeriesPoint[]; // t, llm, tts, stt, telephony
  recommendations: { id: string; title: string; detail: string; impact: "high" | "medium" | "low"; link: string }[];
  characterUsage: {
    sttInputCharactersPerMin: number;
    ttsOutputCharactersPerMin: number;
    sttInputCharacters: number;
    ttsOutputCharacters: number;
    relevantCallMinutes: number;
  };
}

/* ---------- Customer collection context ---------- */

/** Per-customer account/collection data a collection bot runs against.
    Always masked by the API: full phone / loan account numbers are
    write-only and never round-trip. Null means UNKNOWN (distinct from
    false/zero). */
export interface CustomerContext {
  id: string;
  tenantId: string;
  botId: string;
  customerRef?: string | null;
  phoneMasked?: string | null;
  customerName?: string | null;
  dcsName?: string | null;
  lenderName?: string | null;
  loanAccountMasked?: string | null;
  preferredLanguage?: string | null;
  overdueAmount?: number | null;
  totalOutstanding?: number | null;
  minimumPayable?: number | null;
  penalCharges?: number | null;
  daysOverdue?: number | null;
  dueDate?: string | null;
  previousPromiseDate?: string | null;
  partialPaymentAllowed?: boolean | null;
  paymentMethods?: string[] | null;
  securePaymentLinkAvailable?: boolean | null;
  activeOffers?: { label?: string; terms?: string }[] | null;
  offerTerms?: string | null;
  creditReportingStatus?: string | null;
  callbackNumber?: string | null;
  grievanceContact?: string | null;
  paymentStatus: "pending" | "partial" | "completed" | "disputed" | "unknown";
  customerVerified: boolean;
  recordingNoticeRequired: boolean;
  complaintPending: boolean;
  accountDisputed: boolean;
  callbackRequested: boolean;
  callbackRequestedAt?: string | null;
  lastCallId?: string | null;
  lastDisposition?: string | null;
  isFinalTranscript: boolean;
  interruptionDetected: boolean;
  updatedAt?: string | null;
}

/** Writable fields when creating/updating a customer context (full values
    for phone/loan account are accepted on write, returned masked). */
export type CustomerContextInput = Partial<
  Omit<
    CustomerContext,
    | "id" | "tenantId" | "botId" | "phoneMasked" | "loanAccountMasked"
    | "callbackRequested" | "callbackRequestedAt" | "lastCallId"
    | "lastDisposition" | "isFinalTranscript" | "interruptionDetected"
    | "updatedAt"
  > & { phone: string; loanAccountNumber: string }
>;

/** Runtime-owned call-state flags updatable via the call-state endpoint. */
export interface CustomerContextCallState {
  customerVerified?: boolean;
  accountDisputed?: boolean;
  complaintPending?: boolean;
  paymentStatus?: CustomerContext["paymentStatus"];
  callbackRequested?: boolean;
  callbackRequestedAt?: string;
  lastCallId?: string;
  lastDisposition?: string;
  isFinalTranscript?: boolean;
  interruptionDetected?: boolean;
}

/* ---------- Real test calls (Testing → Real call, ESL originate) ---------- */

export type RealCallParamSource = "default" | "config" | "bot" | "generated" | "missing";

export interface RealCallParam {
  name: string;
  value: string;
  mandatory: boolean;
  /** Set by the platform from the bot/number; shown, not editable. */
  platform: boolean;
  source: RealCallParamSource;
}

export interface RealCallCustomerField {
  key: string;
  /** The channel variable it becomes (`customer_name` → `vb_customer_name`). */
  variable: string;
  value: unknown;
  scalar: boolean;
  source: "test_payload";
}

export interface RealCallDefaults {
  botId: string;
  botName: string;
  tenantId: string;
  botStatus: string;
  eslConfigured: boolean;
  eslHost: string;
  callerIdNumber: string;
  voiceChannel: { enabled: boolean; phoneNumber?: string | null; telephonyProvider?: string | null } | null;
  dialTemplate: string;
  application: string;
  systemParams: string[];
  params: RealCallParam[];
  customerData: RealCallCustomerField[];
  runtimeContext: {
    configured: boolean;
    sourceMode: RuntimeContextSourceMode;
    fields: { key: string; label: string; type: string }[];
    allowAdditional?: boolean;
  };
  warnings: string[];
  blockers: string[];
}

export interface RealCallRequest {
  phoneNumber: string;
  /** Channel-variable overrides; omitted = server defaults. */
  params?: Record<string, string>;
  /** Customer data → vb_* variables; omitted = the bot's saved runtime-context test data. */
  customerData?: Record<string, unknown>;
  dialTemplate?: string;
  application?: string;
  confirm?: boolean;
}

export interface RealCallPreview {
  phoneNumber: string;
  phoneMasked: string;
  originationUuid: string;
  variables: Record<string, string>;
  customerVariables: Record<string, string>;
  skippedCustomerFields: { key: string; variable: string; reason: string }[];
  missingMandatory: string[];
  dialString: string;
  application: string;
  command: string;
  warnings: string[];
  notes: string[];
  blockers: string[];
  canStart: boolean;
}

export type RealCallStatus =
  | "dialing" | "answered" | "failed" | "timeout" | "error" | "hungup" | "ended";

export interface RealCallConversation {
  id: string;
  sessionId: string | null;
  botId: string;
  status: string;
  startedAt: string | null;
  durationSec: number;
  disposition: string | null;
  language: string | null;
}

export interface RealCallJob {
  jobId: string;
  botId: string;
  tenantId: string;
  phoneMasked: string;
  originationUuid: string;
  leadId: string;
  status: RealCallStatus;
  detail: string;
  cause: string | null;
  channelUuid: string | null;
  variableNames: string[];
  customerVariables: Record<string, string>;
  dialString: string;
  waitSeconds: number;
  startedAt: string;
  updatedAt?: string;
  conversation?: RealCallConversation | null;
}
