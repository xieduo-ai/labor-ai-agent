// 案件工作台 API：与后端 api/cases.py 的返回结构一一对应。
// 所有金额都来自后端计算器，前端只做展示，不做任何加减。
import { API_BASE } from "./api";

export interface SavedInfo {
  case_id: string;
  version: number;
  created: boolean;
  updated_at: string;
}

export interface CaseProvenance {
  source: string;
  turn: number | null;
  quote: string;
  document_id: string;
  verified: boolean;
}

export interface CaseFact {
  key: string;
  label: string;
  value: string | number | boolean | null;
  unit: string;
  status: string;
  provenance: CaseProvenance;
  notes: string;
}

export interface CaseEvent {
  event_id: string;
  date: string | null;
  label: string;
  description: string;
  provenance: CaseProvenance;
  source_document: string;
}

export interface CaseElement {
  key: string;
  label: string;
  required: boolean;
  status: string;
  burden: string;
  fact_keys: string[];
  evidence_keys: string[];
  finding: string;
  note: string;
}

export interface CaseEvidence {
  key: string;
  label: string;
  kind: string;
  status: "possessed" | "missing" | "disputed" | "not_needed" | string;
  proves: string[];
  source: string;
  note: string;
}

export interface CaseArticle {
  law: string;
  article: string;
  quote: string;
  role: string;
}

export interface CaseIssue {
  issue_id: string;
  key: string;
  label: string;
  claim_type: string;
  status: "candidate" | "supported" | "partial" | "unsupported" | "excluded" | string;
  risk_level: string;
  alternative_group: string;
  summary: string;
  elements: CaseElement[];
  evidence: CaseEvidence[];
  articles: CaseArticle[];
  deadline_keys: string[];
  amount_ids: string[];
  conclusion: string;
  missing_facts: string[];
  notes: string;
}

export interface CaseDeadline {
  deadline_id: string;
  rule_key: string;
  label: string;
  base_event: string;
  base_date: string | null;
  duration: number;
  unit: string;
  due_date: string | null;
  status: string;
  days_left: number | null;
  articles: CaseArticle[];
  note: string;
}

export interface AmountRow {
  label: string;
  value: string;
  law: string;
}

export interface CaseAmount {
  amount_id: string;
  scenario: string;
  label: string;
  inputs: Record<string, number>;
  result: number | null;
  formula: string;
  breakdown: AmountRow[];
  articles: CaseArticle[];
  status: string;
  note: string;
}

export interface CaseJurisdiction {
  region: string;
  contract_performance_place: string;
  employer_location: string;
  chosen: string;
  articles: CaseArticle[];
  note: string;
}

export interface CaseDocument {
  document_id: string;
  doc_type: string;
  title: string;
  content: string;
  citations: CaseArticle[];
  version: number;
  status: string;
  created_at: string;
  notes: string;
}

export interface CaseAudit {
  at: string;
  action: string;
  detail: string;
}

export interface CaseRecord {
  case_id: string;
  title: string;
  status: string;
  region: string;
  relationship: string;
  dispute_summary: string;
  parties: Array<{ party_id: string; role: string; name: string; [k: string]: unknown }>;
  events: CaseEvent[];
  facts: Record<string, CaseFact>;
  issues: CaseIssue[];
  deadlines: CaseDeadline[];
  amounts: CaseAmount[];
  jurisdiction: CaseJurisdiction;
  documents: CaseDocument[];
  audit: CaseAudit[];
  created_at: string;
  updated_at: string;
  notes: string;
}

export interface CaseSummary {
  case_id: string;
  title: string;
  region: string;
  issues: number;
  supported: number;
  partial: number;
  unsupported: number;
  missing_facts: string[];
  deadlines: number;
  urgent: number;
  amounts: number;
  documents: number;
  updated_at: string;
}

export interface CaseListItem {
  case_id: string;
  title: string;
  status: string;
  region: string;
  version: number;
  summary: CaseSummary;
  created_at: string;
  updated_at: string;
}

export interface CaseAnalysisResponse {
  case: CaseRecord;
  summary?: CaseSummary;
  matched_issues: string[];
  missing_facts: string[];
  warnings: string[];
  next_questions: string[];
  saved: SavedInfo | null;
}

export interface ClaimItem {
  label: string;
  amount_id: string;
  amount: number;
  issue_keys: string[];
  basis: string;
  status: string;
  group: string;
}

export interface ClaimPlan {
  primary: ClaimItem[];
  alternates: ClaimItem[];
  total_primary: number;
  total_alternates: number;
  notes: string[];
}

export interface RiskFactor {
  factor: string;
  detail: string;
  impact: number;
}

export interface CaseRisk {
  level: string;
  score: number;
  factors: RiskFactor[];
  actions: string[];
  evidence_gaps: string[];
}

export interface Settlement {
  low: number;
  high: number;
  basis: string;
}

export interface CaseStrategy {
  case_id: string;
  title: string;
  headline: string;
  claim_plan: ClaimPlan;
  risk: CaseRisk;
  settlement: Settlement;
}

export interface VersionItem {
  version: number;
  action: string;
  created_at: string;
  size: number;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`${API_BASE}${path}`, {
    cache: "no-store",
    ...init,
    headers: init?.body
      ? { "Content-Type": "application/json", ...(init.headers || {}) }
      : init?.headers,
  });
  if (!r.ok) {
    let detail = "";
    try {
      detail = (await r.json()).detail || "";
    } catch {
      /* 非 JSON 错误体 */
    }
    throw new Error(detail || `请求失败（HTTP ${r.status}）`);
  }
  return r.json() as Promise<T>;
}

export interface AnalyzeCasePayload {
  text?: string;
  case_id?: string;
  facts?: Record<string, unknown>;
  evidence?: Record<string, string>;
  region?: string;
  as_of?: string;
  use_llm?: boolean;
  save?: boolean;
}

export function analyzeCase(payload: AnalyzeCasePayload): Promise<CaseAnalysisResponse> {
  return request("/api/cases/analyze", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listCases(params: { status?: string; query?: string; limit?: number } = {}) {
  const qs = new URLSearchParams();
  if (params.status) qs.set("status", params.status);
  if (params.query) qs.set("query", params.query);
  if (params.limit) qs.set("limit", String(params.limit));
  const suffix = qs.toString() ? `?${qs}` : "";
  return request<{ cases: CaseListItem[] }>(`/api/cases${suffix}`);
}

export function getCase(caseId: string) {
  return request<{ case: CaseRecord; summary: CaseSummary }>(
    `/api/cases/${encodeURIComponent(caseId)}`
  );
}

export function getStrategy(caseId: string) {
  return request<CaseStrategy>(`/api/cases/${encodeURIComponent(caseId)}/strategy`);
}

export function updateEvidence(caseId: string, evidence: Record<string, string>) {
  return request<CaseAnalysisResponse>(
    `/api/cases/${encodeURIComponent(caseId)}/evidence`,
    { method: "POST", body: JSON.stringify({ evidence }) }
  );
}

export function createDocument(
  caseId: string,
  docType: string,
  asOf?: string
) {
  return request<{ document: CaseDocument; saved: SavedInfo }>(
    `/api/cases/${encodeURIComponent(caseId)}/documents`,
    {
      method: "POST",
      body: JSON.stringify({ doc_type: docType, as_of: asOf || null }),
    }
  );
}

/** 导出链接：后端以附件形式返回，内容与案件里保存的文书逐字一致。 */
export function documentExportUrl(
  caseId: string,
  documentId: string,
  fmt: "docx" | "md" = "docx"
) {
  return `${API_BASE}/api/cases/${encodeURIComponent(caseId)}/documents/${encodeURIComponent(documentId)}/export?format=${fmt}`;
}

export function listVersions(caseId: string) {
  return request<{ versions: VersionItem[] }>(
    `/api/cases/${encodeURIComponent(caseId)}/versions`
  );
}

export function rollbackCase(caseId: string, version: number) {
  return request<{ case: CaseRecord; version: number }>(
    `/api/cases/${encodeURIComponent(caseId)}/rollback/${version}`,
    { method: "POST" }
  );
}

export function deleteCase(caseId: string) {
  return request<{ deleted: string }>(`/api/cases/${encodeURIComponent(caseId)}`, {
    method: "DELETE",
  });
}

export const DOC_TYPES = [
  { value: "arbitration_application", label: "仲裁申请书" },
  { value: "evidence_list", label: "证据清单" },
  { value: "forced_resignation_notice", label: "被迫解除通知书" },
  { value: "demand_letter", label: "催告函" },
] as const;
