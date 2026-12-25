import type {
  Assignment, CaseAction, CaseStatus, CaseSummary, InterlockState, Obligation, RippleOptionKey, Role, SpecVersion, ThreeWayRow, WorkerRow, SiteDetail, CashMovement,
} from '@/lib/api/types';
import type { Tone } from './ui_compat';

/** Codes to words and colours. The words are translation keys. */
type Label = readonly [text: string, tone: Tone];

export const INTERLOCK: Record<InterlockState, Label> = {
  PASS: ['Pass', 'good'], HELD: ['Held', 'warn'], LOCKED: ['Locked', 'bad'], REVIEW: ['Review required', 'warn'],
};
export const BLAST: Record<Obligation['blast_radius'], Label> = {
  LOW: ['Low', 'plain'], MEDIUM: ['Medium', 'plain'], HIGH: ['High', 'warn'], CRITICAL: ['Critical', 'bad'],
};
export const CASE_STATUS: Record<CaseStatus, Label> = {
  OPEN: ['Open', 'warn'], HELD: ['Held', 'warn'], ASKED: ['Question asked', 'warn'],
  APPROVED: ['Approved', 'good'], REJECTED: ['Rejected', 'bad'], DISMISSED: ['Dismissed', 'plain'],
};
export const SEVERITY: Record<CaseSummary['severity'], Label> = {
  LOW: ['Low', 'plain'], MEDIUM: ['Medium', 'warn'], HIGH: ['High', 'bad'],
};
export const CASE_ACTION: Record<CaseAction, string> = {
  APPROVE: 'Approve', HOLD: 'Hold', REJECT: 'Reject', ASK: 'Ask', DISMISS: 'Dismiss',
};
export const SITE_STATUS: Record<string, Label> = {
  OK: ['On track', 'good'],
  WATCH: ['Watch', 'warn'],
  ACTION: ['Action needed', 'bad'],
  ACTIVE: ['Active', 'good'],
  PAUSED: ['Paused', 'warn'],
  CLOSED: ['Closed', 'plain'],
};
export const TASK_STATUS: Record<SiteDetail['tasks'][number]['status'], Label> = {
  PLANNED: ['Planned', 'plain'], ACTIVE: ['Active', 'good'], BLOCKED: ['Blocked', 'bad'], DONE: ['Finished', 'good'],
};
export const MOVEMENT: Record<CashMovement['status'], Label> = {
  VERIFIED: ['Verified', 'good'], RECEIVED: ['Received', 'good'], EXPECTED: ['Expected', 'warn'],
};
export const SPEC_STATUS: Record<SpecVersion['status'], Label> = {
  DRAFT: ['Draft', 'plain'], SUBMITTED: ['Waiting for the engineer', 'warn'], APPROVED: ['Approved', 'good'], SUPERSEDED: ['Superseded', 'plain'],
};
export const FATIGUE: Record<NonNullable<WorkerRow['fatigue']>, Label> = {
  OK: ['Rested', 'good'], WATCH: ['Watch', 'warn'], REST_DUE: ['Rest due', 'bad'],
};
export const HANDSHAKE: Record<ThreeWayRow['handshake_state'], Label> = {
  NOT_STARTED: ['Not started', 'plain'], WAITING_GIVER: ['Waiting for the giver', 'warn'],
  WAITING_RECEIVER: ['Waiting for the receiver', 'warn'], COMPLETE: ['Both confirmed', 'good'],
};
export const OPTION: Record<RippleOptionKey, string> = { AS_IS: 'As is', REBALANCE: 'Rebalance', HOLD: 'Hold' };
export const ROLE: Record<Role, string> = {
  OWNER: 'Owner', PM: 'Project manager', ENGINEER: 'Engineer', ACCOUNTANT: 'Accountant', SUPERVISOR: 'Supervisor', STOREKEEPER: 'Storekeeper',
};

/** The weakest of a worker's checks decides the row. */
export function worstInterlock(assignment: Assignment): InterlockState {
  const order: InterlockState[] = ['LOCKED', 'HELD', 'REVIEW', 'PASS'];
  return order.find((state) => assignment.interlocks.some((item) => item.state === state)) ?? 'REVIEW';
}
