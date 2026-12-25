/**
 * What the screens expect from `/api/v1/*`. The integration architect replaces
 * these with the generated OpenAPI types; API_CONTRACT.md lists every endpoint.
 *
 * Conventions: timestamps are ISO 8601, `*_inr` are rupees, and a value the
 * server does not have is `null` rather than zero.
 */
import type { StructuredFields } from '@/lib/offline/db';

export type Role = 'OWNER' | 'PM' | 'ENGINEER' | 'ACCOUNTANT' | 'SUPERVISOR' | 'STOREKEEPER';
export type Locale = 'en' | 'mr' | 'hi';
export type Iso = string;

export interface Me {
  id: string;
  name: string;
  role: Role;
  avatar_url: string | null;
  full_name?: string;
  org_id?: string | null;
  site_scope_ids?: string[];
  site_names?: string[];
  org_wide?: boolean;
  can_view_financials?: boolean;
  phone_last4?: string | null;
  enrolled_at?: string | null;
  status?: string | null;
}

export interface Metric {
  value: number | null;
  /** 'INR' | 'PERCENT' | 'COUNT' | 'DAYS' | a material unit such as 'bag'. */
  unit: string;
  as_of: Iso | null;
  trace_id?: string | null;
  delta_pct?: number | null;
  series?: number[] | null;
}

/* Preferences --------------------------------------------------------------- */

export type Accent = 'coral' | 'emerald' | 'amber' | 'slate';
export interface Preferences {
  theme: 'light' | 'dark';
  accent: Accent;
  locale: Locale;
  auto_speak: boolean;
  hands_free: boolean;
  /** 0 (picks up whispers) to 1 (only loud, close speech). */
  vad_threshold: number;
  voice_speed: number;
}

/* Overview and shell --------------------------------------------------------- */

export interface Invariant {
  id: string;
  label: string;
  ok: boolean;
  detail: string | null;
}
export interface InvariantReport {
  passed: number;
  total: number;
  as_of: Iso | null;
  items: Invariant[];
}
export interface ReplayState {
  active: boolean;
  label: string | null;
}
export interface Notice {
  id: string;
  title: string;
  body: string | null;
  href: string | null;
  created_at: Iso;
  read: boolean;
}

export interface SitePin {
  id: string;
  name: string;
  zone: string | null;
  lat: number | null;
  lng: number | null;
  status: 'OK' | 'WATCH' | 'ACTION';
}
export interface CapacityRow {
  id: string;
  label: string;
  percent: number | null;
}
export interface Deficit {
  date: string;
  shortfall_inr: number | null;
  as_of: Iso | null;
  trace_id: string | null;
}
export interface Overview {
  workers: Metric;
  sites: Metric;
  safe_to_spend: Metric;
  active_gangs: Metric;
  pending_logs: Metric;
  site_pins: SitePin[];
  capacity: { as_of: Iso | null; rows: CapacityRow[] };
  deficit: Deficit | null;
  ripple_note: string | null;
}

export type InterlockState = 'PASS' | 'HELD' | 'LOCKED' | 'REVIEW';
export interface Obligation {
  id: string;
  party: string;
  voucher_ref: string | null;
  amount_inr: number | null;
  due_date: string | null;
  blast_radius: 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL';
  blast_note: string | null;
  do_not_defer: boolean;
  interlock_state: InterlockState;
  interlock_reason: string | null;
}
export interface ObligationList {
  as_of: Iso | null;
  items: Obligation[];
}

/* Cash ----------------------------------------------------------------------- */

export interface RunwayPoint {
  date: string;
  projected_inr: number | null;
  inflow_inr: number | null;
  outflow_inr: number | null;
}
export interface CashMovement {
  id: string;
  party: string;
  amount_inr: number | null;
  date: string | null;
  status: 'VERIFIED' | 'RECEIVED' | 'EXPECTED';
}
export interface CashRunway {
  as_of: Iso | null;
  points: RunwayPoint[];
  verified: Metric;
  expected: Metric;
  first_deficit_date: string | null;
  next_payroll_label: string | null;
  next_payroll_date: string | null;
  next_payroll: Metric;
  movements: CashMovement[];
  trace_id: string | null;
}

/* Cases ---------------------------------------------------------------------- */

export type CaseStatus = 'OPEN' | 'HELD' | 'ASKED' | 'APPROVED' | 'REJECTED' | 'DISMISSED';
export interface CaseSummary {
  id: string;
  ref: string;
  title: string;
  site_name: string | null;
  kind: string;
  status: CaseStatus;
  severity: 'LOW' | 'MEDIUM' | 'HIGH';
  opened_at: Iso;
  updated_at: Iso;
}
export interface CaseSignal {
  id: string;
  label: string;
  observed: Metric;
  expected: Metric;
  explanation: string | null;
}
export interface DocumentLine {
  label: string;
  value: string | null;
}
export interface CaseEvidence {
  kind: 'PHOTO' | 'TRANSCRIPT' | 'PO' | 'RECEIPT' | 'BILL';
  id: string;
  title: string;
  captured_at: Iso | null;
  image_url: string | null;
  audio_url: string | null;
  transcript: string | null;
  transcript_translation: string | null;
  lines: DocumentLine[];
}
export type CaseAction = 'APPROVE' | 'HOLD' | 'REJECT' | 'ASK' | 'DISMISS';
export interface CaseDetail extends CaseSummary {
  version: number;
  summary: string | null;
  signals: CaseSignal[];
  evidence: CaseEvidence[];
  allowed_actions: CaseAction[];
  history: Array<{ id: string; at: Iso; actor: string; action: string; reason: string | null }>;
}

/* Sites ---------------------------------------------------------------------- */

export interface SiteSummary extends SitePin {
  supervisor_name: string | null;
}
export interface SiteDetail extends SiteSummary {
  as_of: Iso | null;
  attendance: { present: number | null; expected: number | null; as_of: Iso | null };
  stock: StockRow[];
  tasks: Array<{
    id: string;
    title: string;
    status: 'PLANNED' | 'ACTIVE' | 'BLOCKED' | 'DONE';
    progress_percent: number | null;
    due_date: string | null;
    blocked_reason: string | null;
  }>;
  curing: Array<{
    id: string;
    element: string;
    started_at: Iso;
    required_days: number;
    elapsed_days: number;
    complete: boolean;
    engineer_approved_at: Iso | null;
  }>;
  evidence: Array<{ id: string; image_url: string; caption: string | null; captured_at: Iso }>;
}

/* Stock and ledger ------------------------------------------------------------ */

export interface StockRow {
  id: string;
  site_id: string;
  site_name: string;
  material_id: string;
  material_name: string;
  unit: string;
  book: number | null;
  verified: number | null;
  verified_at: Iso | null;
  in_transit: number | null;
  as_of: Iso | null;
  version: number;
}
export interface LedgerEvent {
  id: string;
  sequence: number;
  occurred_at: Iso;
  event_type: string;
  description: string;
  site_name: string | null;
  quantity: number | null;
  unit: string | null;
  actor: string;
  source: string;
  reverses_id: string | null;
  reversed_by_id: string | null;
  version: number;
}
export interface Page<T> {
  items: T[];
  next_cursor: string | null;
  as_of: Iso | null;
}

/* Procurement ----------------------------------------------------------------- */

export interface ProcurementDoc {
  id: string;
  ref: string;
  vendor_name: string;
  material_name: string | null;
  quantity: number | null;
  unit: string | null;
  amount_inr: number | null;
  date: string | null;
  status: string;
  flags: Array<{ kind: 'POSSIBLE_DUPLICATE' | 'POSSIBLE_SPLIT'; explanation: string }>;
}
export interface ThreeWayRow {
  id: string;
  po_ref: string | null;
  receipt_id: string | null;
  receipt_ref: string | null;
  bill_ref: string | null;
  material_name: string;
  unit: string;
  ordered: number | null;
  received: number | null;
  billed: number | null;
  note: string | null;
  handshake_id: string | null;
  handshake_state: 'NOT_STARTED' | 'WAITING_GIVER' | 'WAITING_RECEIVER' | 'COMPLETE';
}
export interface VendorScore {
  id: string;
  name: string;
  deliveries: number;
  on_time_percent: number | null;
  full_quantity_percent: number | null;
}
export interface Procurement {
  as_of: Iso | null;
  orders: ProcurementDoc[];
  receipts: ProcurementDoc[];
  bills: ProcurementDoc[];
  compare: ThreeWayRow[];
  vendors: VendorScore[];
  materials: Array<{ id: string; name: string; unit: string }>;
}
export interface PriceHistory {
  as_of: Iso | null;
  unit: string;
  points: Array<{ date: string; vendor_name: string; price_inr: number | null }>;
}
export interface Handshake {
  id: string;
  receipt_id: string;
  state: ThreeWayRow['handshake_state'];
  giver_name: string;
  receiver_name: string;
  expires_at: Iso | null;
}

/* Specs, workforce ------------------------------------------------------------- */

export interface SpecVersion {
  id: string;
  spec_code: string;
  title: string;
  version_no: number;
  version: number;
  status: 'DRAFT' | 'SUBMITTED' | 'APPROVED' | 'SUPERSEDED';
  element: string | null;
  parameters: DocumentLine[];
  change_note: string | null;
  approved_by: string | null;
  approved_at: Iso | null;
  updated_at: Iso;
}

export interface Interlock {
  key: string;
  label: string;
  state: InterlockState;
  reason: string | null;
}
export interface Assignment {
  id: string;
  worker_name: string;
  task_title: string;
  site_name: string;
  interlocks: Interlock[];
  labour_cost_inr: number | null;
  net_payable_inr: number | null;
  labour_cost_trace_id: string | null;
  net_payable_trace_id: string | null;
}
export interface WorkerRow {
  id: string;
  name: string;
  trade: string | null;
  site_name: string | null;
  /** Skill id to level 0-5; a missing skill has not been assessed. */
  skills: Record<string, number>;
  hours_7d: number | null;
  consecutive_days: number | null;
  fatigue: 'OK' | 'WATCH' | 'REST_DUE' | null;
}
export interface Workforce {
  as_of: Iso | null;
  skills: Array<{ id: string; label: string }>;
  workers: WorkerRow[];
  assignments: Assignment[];
}
export interface AssignmentBasis {
  as_of: Iso | null;
  funnel: Array<{ label: string; remaining: number; reason: string | null }>;
  weights: Array<{
    label: string;
    weight_percent: number;
    score: number | null;
    origin: 'SHEET' | 'ASSUMED';
  }>;
  total_score: number | null;
}

/* Assumptions and maths ---------------------------------------------------------- */

export interface Assumption {
  key: string;
  label: string;
  unit: string;
  min: number;
  max: number;
  step: number;
  saved_value: number | null;
  default_value: number;
  origin: 'SHEET' | 'ASSUMED' | 'OWNER';
}
export interface AssumptionSet {
  as_of: Iso | null;
  version: number;
  items: Assumption[];
}
export interface AssumptionPreview {
  as_of: Iso | null;
  effects: Array<{ label: string; unit: string; before: number | null; after: number | null }>;
}
export interface FormulaTrace {
  id: string;
  title: string;
  as_of: Iso | null;
  formula_trace_json: {
    formula: string;
    inputs: Array<{ label: string; value: number | string | null; unit: string | null; source: string | null; as_of: Iso | null }>;
    steps: Array<{ label: string; expression: string; result: number | string | null; unit: string | null }>;
    result: { label: string; value: number | string | null; unit: string | null };
  };
}

/* Ripple -------------------------------------------------------------------------- */

export type PriorityMode = 'deadline' | 'cash' | 'cost';
export type RippleOptionKey = 'AS_IS' | 'REBALANCE' | 'HOLD';
export interface PrimitiveParam {
  key: string;
  label: string;
  type: 'number' | 'date' | 'text' | 'choice';
  unit: string | null;
  min: number | null;
  max: number | null;
  options: Array<{ value: string; label: string }> | null;
}
export interface PrimitiveSpec {
  kind: string;
  label: string;
  params: PrimitiveParam[];
}
export interface Primitive {
  kind: string;
  params: Record<string, string | number | null>;
  summary: string | null;
}
export interface RippleCatalogue {
  presets: Array<{ id: string; label: string; primitives: Primitive[] }>;
  primitives: PrimitiveSpec[];
}
export interface RippleParse {
  primitives: Primitive[];
  not_understood: string | null;
}
export interface RippleOption {
  key: RippleOptionKey;
  title: string;
  summary: string | null;
  delta_net_inr: number | null;
  slip_days: number | null;
  first_deficit_date: string | null;
  actions: string[];
  recommended: boolean;
  trace_id: string | null;
}
export interface RippleRun {
  id: string;
  snapshot_hash: string;
  as_of: Iso | null;
  options: RippleOption[];
}
export interface RippleCommit {
  id: string;
  label: string;
  option_key: RippleOptionKey;
  committed_at: Iso;
  actor: string;
  can_roll_back: boolean;
  rolled_back_at: Iso | null;
  version: number;
}

/* Tally ------------------------------------------------------------------------------ */

export interface TallyPreflight {
  as_of: Iso | null;
  ready: boolean;
  checks: Array<{ id: string; label: string; ok: boolean; detail: string | null }>;
}
export interface TallyMapping {
  as_of: Iso | null;
  version: number;
  ledgers: string[];
  rows: Array<{ key: string; source_label: string; tally_ledger: string | null }>;
}
export interface TallyExport {
  id: string;
  state: 'QUEUED' | 'BUILDING' | 'READY' | 'FAILED';
  voucher_count: number | null;
  download_url: string | null;
  error: string | null;
}
export interface TallyResponse {
  created: number;
  altered: number;
  ignored: number;
  errors: Array<{ voucher_ref: string | null; message: string }>;
}

/* Audit --------------------------------------------------------------------------------- */

export interface ChangeEvent {
  id: string;
  at: Iso;
  actor: string;
  entity_type: string;
  entity_label: string;
  action: string;
  reason: string | null;
  changes: FieldChange[];
}
export interface FieldChange {
  field: string;
  before: unknown;
  after: unknown;
  redacted?: boolean;
}

/* Settings -------------------------------------------------------------------------------- */

export interface UserRow {
  id: string;
  name: string;
  role: Role;
  phone_last4: string | null;
  site_names: string[];
  enrolled_at: Iso | null;
  active: boolean;
}
export interface Enrolment {
  enrol_url: string;
  expires_at: Iso;
}
export interface UnitRow {
  code: string;
  label: string;
  base_unit: string | null;
  factor: number | null;
}
export interface ImportSheet {
  file_name: string;
  sheet_name: string;
  target: string | null;
  to_insert: number;
  to_update: number;
  unchanged: number;
  rejected: Array<{ row: number; reason: string }>;
}
export interface ImportPreview {
  id: string;
  version: number;
  sheets: ImportSheet[];
  skill_synonyms: Array<{ from_text: string; to_skill: string; confirmed: boolean }>;
}
export interface Brief {
  text: string;
  audio_url: string | null;
  as_of: Iso | null;
}

/* Help, WhatsApp, voice feed ----------------------------------------------------------------- */

export interface HelpAnswer {
  question: string | null;
  answer: string;
  links: Array<{ label: string; href: string }>;
}
export interface SimMessage {
  id: string;
  direction: 'IN' | 'OUT';
  text: string;
  at: Iso;
}
export interface VoiceLogRow {
  id: string;
  at: Iso;
  speaker_name: string;
  site_name: string | null;
  audio_url: string | null;
  duration_s: number | null;
  transcript: string | null;
  transcript_translation: string | null;
  extracted_action: string | null;
  confidence_percent: number | null;
  interlock_state: InterlockState;
}
export interface VoiceFeed {
  logs_today: Metric;
  sites_reporting: Metric;
  auto_matched: Metric;
  pending_action: Metric;
  match_by_site: { as_of: Iso | null; rows: CapacityRow[] };
  rows: VoiceLogRow[];
}

/* Field ---------------------------------------------------------------------------------------- */

export interface FieldMaterial {
  id: string;
  /** Names an icon in components/voice/MaterialIcon.tsx. */
  icon: string;
  label: Record<Locale, string>;
  unit_code: string;
  unit_label: Record<Locale, string>;
  pack_quantity: number | null;
  pack_unit: string | null;
}
export interface FieldContext {
  user_id: string;
  site: { id: string; name: string } | null;
  materials: FieldMaterial[];
  vendors: Array<{ id: string; name: string }>;
}

export type ServerDraftState =
  | 'PROCESSING'
  | 'AWAITING_CONFIRMATION'
  | 'COMMITTED'
  | 'NOT_UNDERSTOOD'
  | 'REJECTED';

export interface Proposal {
  version: number;
  icon: string;
  title: string;
  quantity: number | null;
  unit_label: string | null;
  pack_quantity: number | null;
  pack_unit: string | null;
  vendor_label: string | null;
  site_label: string | null;
  readback_text: string;
  readback_audio_url: string | null;
}
export interface ServerDraft {
  id: string;
  state: ServerDraftState;
  proposal: Proposal | null;
}

export interface DraftSubmission {
  kind: 'RAW' | 'STRUCTURED';
  client_draft_id: string;
  locale: Locale;
  site_id: string | null;
  captured_at: Iso;
  attachments: Array<{ role: 'photo' | 'audio'; object_key: string; sha256: string; content_type: string }>;
  fields?: StructuredFields;
  readback_done_at?: Iso;
  confirmed_at?: Iso;
  expected_version?: number | null;
}
export interface UploadTicket {
  upload_url: string;
  headers: Record<string, string>;
  object_key: string;
  /** True when the store already holds these bytes, so no upload is needed. */
  exists: boolean;
}
