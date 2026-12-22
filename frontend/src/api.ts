// Thin client for the BeOnTrack API. Cookies carry the session; writes send the CSRF token.

function csrf(): string {
  return document.cookie.split("; ").find((c) => c.startsWith("bot_csrf="))?.split("=")[1] ?? "";
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method,
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(method === "GET" ? {} : { "x-csrf-token": csrf() }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(res.status, typeof data.detail === "string" ? data.detail : res.statusText);
  return data as T;
}

export const api = {
  get: <T>(path: string) => call<T>("GET", path),
  post: <T>(path: string, body: unknown = {}) => call<T>("POST", path, body),
  patch: <T>(path: string, body: unknown = {}) => call<T>("PATCH", path, body),
  put: <T>(path: string, body: unknown = {}) => call<T>("PUT", path, body),
  del: <T>(path: string) => call<T>("DELETE", path),
};

export type Me = { id: number; name: string; username: string; department: string | null; title: string | null; photo: string | null; capabilities: string[];
  goals_optional?: boolean };  // executives: goals and the self-appraisal are optional
export type ProfileFields = { name: string; title: string; location: string; phone: string; photo: string };
export type ProfileReq = {
  id: number; status: string; requested: Partial<ProfileFields>; previous: Partial<ProfileFields>; applied: Partial<ProfileFields> | null;
  decision_note: string | null; created_at: string; decided_at: string | null;
  person?: { id: number; name: string; title: string | null; department: string | null; photo: string | null }; current?: ProfileFields; decided_by?: string | null;
};
export type MyProfile = { profile: ProfileFields & { department: string | null }; pending: ProfileReq | null; recent: ProfileReq[] };
export type Milestone = { label: string; date: string; end?: string; by?: boolean };
/** The cycle this person sees. source: their own HR choice (self), HR's choice for everyone, or the open quarter (default). */
export type Cycle = {
  code: string; start: string; end: string; window_open: string; window_close: string; today: string; milestones: Milestone[];
  label: string; type: "QUARTERLY" | "ANNUAL"; is_open: boolean; source: "self" | "everyone" | "default";
  set_by: string | null; set_at: string | null; default_code: string;
  everyone: { code: string; label: string; set_by: string | null; set_at: string } | null;
};
export type CycleOption = { code: string; label: string; type: "QUARTERLY" | "ANNUAL"; start: string; end: string; window_open: string; window_close: string; is_open: boolean };
export type CycleOptions = { quarterly: CycleOption[]; yearly: CycleOption[]; current: Omit<Cycle, "start" | "end" | "window_open" | "window_close" | "today" | "milestones"> };
/** Target vs actual for a goal: pct = (current - start) / (target - start), capped 0-100. Null = no measurable target. */
export type Metric = {
  label: string; unit: string; start: number; target: number; current: number; recorded: boolean;
  pct: number; exceeded: boolean; direction: "up" | "down"; updated_at: string | null;
};
/** One of the four goal types; a goal's `category` holds its label. */
export type GoalType = { key: "customer_success" | "company" | "own" | "future"; label: string; hint: string };
export type ProgressHistory = { goal_id: number; metric: Metric | null; history: { value: number; note: string; by: string; at: string }[] };
export type Goal = {
  id: number; title: string; category: string; weight: number; status: string; success_criteria: string;
  linked_jira: number; linked_jira_done: number; linked_jira_approved?: number; weightage_limit?: number; coverage: string; metric: Metric | null;
  awaiting?: string; recommended_weight?: number | null; manager_reason?: string | null;
  change_request?: { title: string | null; success_criteria: string | null; weight: number | null; reason: string | null; at: string } | null; change_declined?: string | null;
  delete_request?: { by: "employee" | "manager"; by_name: string; reason: string | null; at: string | null } | null; delete_declined?: string | null;
  manager_change?: { from: number; to: number; reason: string; at: string } | null;
};
export type Issue = {
  key: string; summary: string; issue_type: string; status: string; resolved: string | null; updated: string | null;
  assignee: string | null; flagged: string | null; assigned_to_me: boolean; relation: string; involvement: string[];
  linked_goal_id: number | null; linked_goal_type?: string | null; link_id: number | null; contribution_role: string | null; contribution_roles?: string[]; contribution_note: string | null; effort?: string | null; effort_basis?: string | null; auto_linked?: boolean; auto_reason?: string | null;
  approval_status?: string | null; manager_comment?: string | null; suggested_type?: string | null; suggested_reason?: string | null;
  suggested_goal_id: number | null;
};
export type JiraResult = { available: boolean; appraisal_locked?: boolean; reason?: string; source?: string; jql: string; query_note?: string | null; default_jql?: string; refreshed_at?: string; issues: Issue[] };
export type GoalEvidence = {
  goal: Goal;
  jira: { link_id: number; key: string; summary: string; status: string; resolved: string | null; contribution_role: string; contribution_roles?: string[]; contribution_note: string; effort?: string | null; effort_basis?: string | null; approval_status?: string; manager_comment?: string | null }[];
};
export type Claim = { text: string; source_type: string; evidence_refs: string[]; label: string };
export type Appraisal = {
  id: number; cycle: string; status: string; version: number; summary: string; questions: string[];
  goals: { goal_id: number; title: string; weight: number; outcome: string; metric: Metric | null; claims: Claim[] }[];
  /** Only on a fresh draft: who drafted it and the agent's steps (metadata only: tools and outcomes, never record text). */
  drafted_by?: "agent" | "single_call";
  agent?: AgentTrace | null;
};
export type AgentTrace = { plan: string[]; result: string | null;
  steps: { step: number; tool: string | null; goal_id?: number | null; ok: boolean; items?: number; error?: string }[] };
export type Coach = {
  status: {
    today: { resolved_to_link: number; evidence_added: number };
    week: { evidence_added: number; resolved_to_link: number; goals_without_recent_evidence: number; goals_at_risk: number };
    days_left: number; window_close: string; jira_available: boolean; closed?: boolean;
  };
  reminders: { kind: string; text: string; action: { tab: string; issue?: string; label: string } }[];
  tips: { goal_id: number; goal_number: number | null; goal_type: string | null; text: string }[];
  tips_source: "ai" | "rules"; tips_provider: string | null; tips_note: string | null;
};
export type OrgPerson = {
  id: number; name: string; title: string | null; department: string; team: string | null; manager_id: number | null;
  location: string | null; photo: string | null; start_date: string | null; direct_reports: number; goals: number | null; stage: string;  // goals null and stage "not_shown" for Leadership
};
export type Org = {
  cycle: string; root_id: number; root_ids?: number[]; note: string; read_only?: boolean; people: OrgPerson[];  // read_only: executives (structure only, no changes)
  departments: { name: string; people: number; head_id: number | null; reports_to_id: number | null; teams: { name: string; member_ids: number[] }[] }[];
};
export type HrRecord = {
  person: { id: number; name: string; title: string | null; manager: string | null; department?: string | null; location?: string | null; start_date?: string | null };
  cycle: string; reason: string; note: string; profile_only: boolean;  // Leadership team: profile only
  goals: (Goal & {
    jira: { key: string; summary: string; status: string; resolved: string | null; contribution_role: string; contribution_roles?: string[]; contribution_note: string; weightage?: number | null;
            approval_status?: string | null; manager_comment?: string | null; effort?: string | null; description?: string | null }[];
  })[];
  appraisal: Appraisal | null;
  review: { status: string; feedback: string; rating: string | null; submitted_at: string | null; acknowledged: boolean } | null;
};
export type HrDoc = { slug: string; title: string; category: string; updated: string | null; summary: string; body?: string };
/** A matching section of an HR document (keyword search, no AI). */
export type HrDocHit = { id: string; slug: string; title: string; category: string; section: string; snippet: string; score: number };
export type HrDocSource = { id: string; slug: string; title: string; section: string };
/** AI answer from the HR documents only; every part cites the sections it used (checked in code). */
export type HrDocAnswer = { in_documents: boolean; basis: "documents" | "not_found" | "declined"; parts: { text: string; sources: HrDocSource[] }[] };
/** also_searched: words the search added: from the HR search skill's meaning groups ("guide") and from the AI ("ai"). */
export type HrDocAsk = { question: string; answer: HrDocAnswer | null; results: HrDocHit[]; note: string | null; highlight?: string[];
  also_searched?: { guide: string[]; ai: string[] } };
export type Activity = { at: string; action: string; text: string; goal: string | null };
export type Reviewee = { user_id: number; name: string; stage: string; appraisal_id: number | null; approved?: boolean; rating?: string | null; feedback?: string | null; goals_to_agree?: number; goals_with_employee?: number; delete_requests?: number; change_requests?: number };
