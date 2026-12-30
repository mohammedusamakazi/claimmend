// Thin typed client for the ClaimMend API. Cookies carry the session; no tokens in the browser.
export type Role = "operator" | "billing" | "coder" | "owner";
export type Me = { username: string; role: Role; demo: boolean };

export type CaseSummary = {
  id: number; claim: string; encounter: string; payer: string; doctor: string; service_date: string;
  state: string; total: string; reasons: string[]; blocking: number; warnings: number;
  deadline: string | null; escalation: string | null;
};
export type Queue = { counts: Record<string, number>; cases: CaseSummary[] };

export type Fix = { kind: string } & Record<string, unknown>;
export type Proposal = {
  id: number; case_id: number | null; action: string; payload: { fix?: Fix } & Record<string, unknown>;
  source: string; rationale: string; confidence: number | null; outcome: string; reasons: string[];
  approver_role: string | null; approvals_needed: number;
  approvals: { role: string; decision: string; user_id: number }[];
  value_delta: string; status: string; staff_verdict: string | null; result: Record<string, unknown>;
  created_at: string | null;
};
export type Finding = {
  id: number; source: string; rule: string; reason: string | null; severity: "block" | "warn" | "info";
  message: string; item: number | null; evidence: Record<string, string>; status: string;
};
export type ClaimView = {
  patient: string; gender: string; age: number; specialty: string;
  diagnoses: { sequence: number; code: string; display: string; type: string | null }[];
  items: { sequence: number; code: string; display: string; serviced: string; quantity: string | null; net: string }[];
  supporting_info: { sequence: number; category: string; text: string | null; quantity: string | null; unit: string | null }[];
  preauth_refs: string[];
};
export type CaseDetail = {
  case: CaseSummary; skip_reason?: string; claim?: ClaimView; claim_error?: string; note?: string | null;
  findings?: Finding[]; proposals?: Proposal[];
  messages?: { direction: string; channel: string; body: string; at: string }[];
  drafts?: { id: number; kind: string; text: string; reason_codes: string[] }[];
  audit?: { at: string; actor: string; event: string; data: Record<string, unknown> }[];
  restricted?: boolean;
  restricted_findings?: { rule: string; reason: string; severity: string; status: string }[];
};
export type UserRow = { username: string; role: Role; disabled: boolean; created: string };
export type Skipped = { id: number; claim: string; payer: string; service_date: string; reason: string };
export type Payer = { license: string; name: string; model: string; source: string; approved_by: string; approved_on: string };
export type Learned = {
  id: number; payer: string; rule: string; params: Record<string, unknown>; why: string;
  cases: number[]; status: string; version: number;
};
export type Report = {
  days: number; claims: number; skipped_payer: number; states: Record<string, number>; value_sar: string;
  paid_sar: string; first_pass: { responses: number; accepted: number; acceptance: number | null };
  rejections: { reason: string; count: number; value_sar: string }[];
  by_payer: Record<string, Record<string, number>>; rejections_by_doctor: Record<string, number>;
  predicted_before_sending: number; missed_by_rules: number; actions_executed: Record<string, number>;
  staff_minutes_saved: number; doctor_queries: { sent: number; answered: number }; learned_rules: Record<string, number>;
};
export type Settings = {
  kill_switch: boolean; autonomy: Record<string, number>; payers: Payer[]; payer_list_version: number; clinic: string;
};

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    credentials: "same-origin",
    headers: init?.body ? { "Content-Type": "application/json" } : undefined,
    ...init,
  });
  if (!response.ok) {
    let detail = response.statusText;
    try { detail = (await response.json()).detail ?? detail; } catch { /* not JSON */ }
    throw new ApiError(response.status, String(detail));
  }
  return response.json() as Promise<T>;
}

const post = <T,>(path: string, body: unknown) =>
  call<T>(path, { method: "POST", body: JSON.stringify(body) });

export const api = {
  me: () => call<Me>("/api/auth/me"),
  login: (username: string, password: string) => post<Me>("/api/auth/login", { username, password }),
  logout: () => post<{ ok: boolean }>("/api/auth/logout", {}),
  queue: (state?: string) => call<Queue>(`/api/queue${state ? `?state=${state}` : ""}`),
  caseDetail: (id: number) => call<CaseDetail>(`/api/cases/${id}`),
  recheck: (id: number) => post<CaseSummary>(`/api/cases/${id}/recheck`, {}),
  markSent: (id: number) => post<CaseSummary>(`/api/cases/${id}/sent`, {}),
  proposals: (state = "pending") => call<Proposal[]>(`/api/proposals?state=${state}`),
  decide: (id: number, approve: boolean, comment = "") =>
    post<Proposal>(`/api/proposals/${id}/decide`, { approve, comment }),
  verdict: (id: number, verdict: "agree" | "disagree" | "critical") =>
    post<Proposal>(`/api/proposals/${id}/verdict`, { verdict }),
  skipped: () => call<{ cases: Skipped[] }>("/api/skipped"),
  poll: () => post<{ read: number; processed: number; waiting: number; failed: number }>("/api/his/poll", {}),
  settings: () => call<Settings>("/api/settings"),
  killSwitch: (on: boolean) => post<{ kill_switch: boolean }>("/api/settings/kill-switch", { on }),
  setAutonomy: (action: string, level: number) =>
    post<{ applied: number }>("/api/settings/autonomy", { action, level }),
  addUser: (username: string, role: string, password: string) =>
    post<{ username: string }>("/api/users", { username, role, password }),
  users: () => call<UserRow[]>("/api/users"),
  setPassword: (username: string, password: string, current_password = "") =>
    post<{ ok: boolean }>(`/api/users/${encodeURIComponent(username)}/password`, { password, current_password }),
  disableUser: (username: string, disabled: boolean) =>
    post<{ disabled: boolean }>(`/api/users/${encodeURIComponent(username)}/disable`, { disabled }),
  report: (days = 30) => call<Report>(`/api/reports/summary?days=${days}`),
  learned: () => call<Learned[]>("/api/learned"),
  decideLearned: (id: number, approve: boolean) => post<{ status: string }>(`/api/learned/${id}/decide`, { approve }),
  verifyAudit: () =>
    call<{ ok: boolean; checked: number; first_bad_id: number | null; reason: string }>("/api/audit/verify"),
};

const ACTIONS: Record<string, string> = {
  mark_ready: "Mark ready to send from the HIS",
  send_doctor_query: "Ask the doctor",
  attach_existing_document: "Attach a document",
  schedule_recheck: "Check again later",
  write_off: "Write off",
  draft_appeal: "Draft an appeal",
  draft_information_message: "Draft a reply to the insurer",
  escalate: "Hand to a person",
};

// One plain sentence per proposal, so staff never have to read JSON.
export function describe(p: Proposal): string {
  const fix = p.payload.fix;
  if (p.action !== "apply_claim_fix" || !fix) return ACTIONS[p.action] ?? p.action;
  switch (fix.kind) {
    case "set_supporting_text": return `Set ${fix.category} to "${fix.text}"`;
    case "set_vital_sign": return `Set ${fix.category} to ${fix.value}`;
    case "set_diagnosis_type": return `Mark diagnosis ${fix.sequence} as ${fix.diagnosis_type}`;
    case "set_item_quantity": return `Set line ${fix.sequence} quantity to ${fix.quantity}`;
    case "recalculate_amounts": return "Recalculate line and total amounts";
    case "add_preauth_ref": return `Reference prior authorization ${fix.ref}`;
    case "set_occupation": return `Set occupation to ${fix.occupation}`;
    case "replace_service_code": return `Bill line ${fix.sequence} as ${fix.code} (${fix.display})`;
    case "add_attachment": return `Attach ${fix.title}`;
    default: return fix.kind;
  }
}
