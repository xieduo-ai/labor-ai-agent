// 后端 API 地址：**运行时判定**，不能在模块加载期就烤死。
//
// 事故背景：静态导出时 Dockerfile 没注入 NEXT_PUBLIC_API_BASE，旧写法把
// "http://localhost:8000" 烤进了 chunk，浏览器在线上打开站点后所有请求都打向
// 访客本机的 8000 端口，必然 Failed to fetch。
//
// 规则（优先级从高到低）：
//   1. 显式注入的 NEXT_PUBLIC_API_BASE（含显式空串 = 同源相对路径）；
//   2. 浏览器里 host 是 localhost / 127.0.0.1 → 本地后端 http://localhost:8000；
//   3. 其余情况（线上域名、SSR/构建期无 window）→ 空串（同源相对路径）。
const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "::1", "[::1]"]);

export function resolveApiBase(hostname?: string | null): string {
  const injected = process.env.NEXT_PUBLIC_API_BASE;
  if (typeof injected === "string") return injected.replace(/\/$/, "");

  const host =
    hostname ?? (typeof window !== "undefined" ? window.location.hostname : "");
  if (!host) return ""; // SSR / 静态导出期：不固定任何绝对地址
  return LOCAL_HOSTS.has(host) ? "http://localhost:8000" : "";
}

let apiBaseCache: string | null = null;

/** 首次调用时求值并缓存：避免模块加载期（window 还不存在）就定下来。 */
export function getApiBase(): string {
  if (apiBaseCache === null) apiBaseCache = resolveApiBase();
  return apiBaseCache;
}

// ---------- 类型（与后端 pydantic 模型一一对应） ----------

export interface QASource {
  law_name: string;
  article_no: string;
  text?: string;
  /** 关联条文 / 新规适用等来源标记；普通检索命中为空 */
  via?: string;
  /** 法理排序模型给出的候选内选择理由，不是独立法律依据 */
  match_reason?: string;
}

export interface QAResponse {
  answer: string;
  sources: QASource[];
  /** 领域前置判定结果，与 /api/agent/stream 的 domain 事件对齐 */
  in_domain?: boolean;
  topic?: string;
  notice?: string;
  /** 类案命中（独立索引，见 src/case_index.py） */
  cases?: SearchVizCase[];
  /**
   * 引用核验与安全闸审计：字段名与 /api/agent/stream 的 done 事件一致，
   * 快问答也走同一套闭集条号选择与兜底标注（见 src/citation.py）。
   * generation_audit.suppression 会如实标注 "none"（非流式没有生成期抑制）。
   */
  citation_audit?: CitationAudit | null;
  unverified_articles?: string[];
  guard_audit?: GuardAudit | null;
  generation_audit?: GenerationAudit | null;
}

export interface LegalBasis {
  law: string;
  article: string;
  quote: string;
  exists: boolean;
  quote_ok: boolean;
}

export interface ReviewItem {
  clause: string;
  clause_label: string;
  /** 该条在合同中的序号（前端按 clause 事件挂上，用于和原文索引对齐） */
  seq?: number;
  issue: string;
  risk_level: "高" | "中" | "低" | "无" | "未知";
  risk_type: string;
  suggestion: string;
  insufficient_basis: boolean;
  legal_basis: LegalBasis[];
  /** 「如果签了会怎样」：量化后果，人话。无则「—」 */
  consequence: string;
}

/** 后端 meta 事件里的原文条款索引：审查开始前就能铺出左侧原文栏 */
export interface ClauseRef {
  seq: number;
  label: string;
  text: string;
}

/** 合同要素字段：source=rule 表示代码计算，model 表示模型抽取 */
export interface ContractFactField {
  key: string;
  label: string;
  value: string;
  quote: string;
  source: "rule" | "model";
  /** 模型字段的 quote 是否逐字命中原文；规则字段恒为 true */
  verified: boolean | null;
}

export interface ElementCheck {
  level: "高" | "中" | "低" | "通过";
  title: string;
  detail: string;
  rule: string;
}

/** 合同要素核对表（/api/review* 的 facts 事件） */
export interface ContractFacts {
  fields: ContractFactField[];
  checks: ElementCheck[];
  summary: {
    total: number;
    found: number;
    verified: number;
    missing: number;
    high: number;
    mid: number;
    low: number;
  };
  extract_ok: boolean;
  note: string;
}

/** 修订稿：revised=模型已改写；manual=仅保留修改建议，需人工改 */
export interface RevisionItem {
  seq: number;
  label: string;
  original: string;
  revised: string;
  changes: string[];
  status: "revised" | "manual";
}

export interface RevisionResult {
  ok: boolean;
  items: RevisionItem[];
  skipped: number;
  note: string;
}


export interface ReviewSummary {
  clauses: number;
  /** 审查失败的条款数，>0 时结果不完整，前端要显式提示 */
  failed: number;
  issues: number;
  high: number;
  mid: number;
  low: number;
  insufficient_basis: number;
  /** 没有任何引用时为 null（不能报 100%） */
  citation_valid_rate: number | null;
  quote_match_rate: number | null;
}

// SSE 事件：与后端 api/review_stream.py 的事件序列一致
export type ReviewStreamEvent =
  | { event: "meta"; clauses: number; clause_index?: ClauseRef[] }
  | { event: "clause"; index: number; total: number; items: ReviewItem[] }
  | { event: "facts"; facts: ContractFacts }
  | { event: "revision_start"; clauses: number; note: string }
  | ({ event: "revision" } & RevisionResult)
  | { event: "done"; summary: ReviewSummary }
  | { event: "error"; message: string; index?: number }
  // 多模态专属：开始识别 / 识别完成（原文供用户核对）
  | { event: "extract_start"; note: string }
  | {
      event: "extract";
      text: string;
      method: "vision" | "pdf_text" | "pdf_vision" | string;
      pages: number;
      chars: number;
    };

/** 用户原话中提取出的一项事实；origin 区分本轮陈述与历史轮次继承 */
export interface FactSlot {
  value: string | number | boolean;
  evidence: string;
  label: string;
  display: string;
  turn: number;
  origin: "current" | "history";
}

/** 计算前事实闸门：只合并用户消息，不采信助手历史回答 */
export interface FactAudit {
  slots: Record<string, FactSlot>;
  known: string[];
  claims: string[];
  claim_labels: string[];
  required: string[];
  missing: string[];
  missing_labels: string[];
  complete: boolean;
  turns: number;
  carried_from_history: string[];
}

// SSE 事件：与后端 api/agent.py 的事件序列一致
export type AgentStreamEvent =
  // 进入工具循环之前的领域前置判定（src/domain_guard.py）。
  // in_domain=false 时后端短路：不检索法条、不调工具、不生成类案。
  | { event: "domain"; in_domain: boolean; topic: string; notice: string; confidence: string }
  // 领域内、工具循环前推送；多轮补充事实时会带来源轮次
  | ({ event: "facts" } & FactAudit)
  // 复杂任务第一步：模型自主登记的执行计划（src/tools.plan_tasks）
  | { event: "plan"; goal: string; steps: string[] }
  | {
      event: "step";
      kind: "tool_call" | "tool_result";
      tool: string;
      label: string;
      /** tool_call 时的入参 */
      args?: Record<string, unknown>;
      /** tool_result 时的一行摘要 */
      detail?: string;
      /** tool_result 时的完整返回，用于展示法条原文 / 金额构成 */
      result?: Record<string, unknown>;
    }
  | { event: "token"; text: string }
  // 输出前的计划核对发现硬缺口，后端已补跑一轮工具（最多一次）
  | { event: "repair"; reasons: string[] }
  // 缺关键事实时的主动追问（后端短路，不进工具循环）；question 同时以 token 流式输出
  | ({ event: "clarify" } & ClarifyInfo)
  // 多路径结论一致度：在最终回答前推送，低于阈值时后端会降级或拒答
  | ({ event: "uncertainty" } & UncertaintyAudit)
  | {
      event: "done";
      tools_used: string[];
      rounds: number;
      citation_audit?: CitationAudit | null;
      in_domain?: boolean;
      /** 计划承诺的工具与实际调用的核对结果 */
      plan_audit?: PlanAudit | null;
      fact_audit?: FactAudit | null;
      /** 计算参数被事实闸门拦截的次数，不计入 tools_used */
      fact_blocks?: number;
      /** 本次是否触发过自修复 */
      repaired?: boolean;
      repair_reasons?: string[];
      /** 输出安全闸命中记录：绝对化承诺/越界意见已在服务端被改写 */
      guard_audit?: GuardAudit;
      /** 回答里被生成期抑制的白名单外条号（本次检索/选择集合外） */
      unverified_articles?: string[];
      /** 生成期约束审计：闭集选择 + 短语级抑制（等效实现，非解码期 mask） */
      generation_audit?: GenerationAudit | null;
      /** 多路径一致度；缺失（采样不足）时为 null，前端不渲染这一项 */
      uncertainty?: UncertaintyAudit | null;
      /** 本次是否为追问短路 */
      clarify?: ClarifyInfo | null;
    }
  | { event: "error"; message: string };

/** 生成期约束审计（src/constraint.py + api/agent.py） */
export interface GenerationAudit {
  /** closed_set_tool+phrase_suppress = 闭集工具 + 短语级抑制 */
  mode: string;
  /** equivalent = 等效实现，不是真 constrained decoding */
  constraint: "equivalent" | "none" | string;
  citation_selection?: {
    mode: string;
    constraint?: string;
    selected: string[];
    rejected?: string[];
    error?: string;
  };
  allowed_articles: string[];
  suppressed_articles: number;
  suppressed_amounts: number;
  posthoc_article_rewrites: number;
  posthoc_amount_rewrites: number;
}

/** 多路径一致度（src/uncertainty.py） */
export interface UncertaintyAudit {
  /** 结论要点两两 Jaccard 均值（0~1） */
  agreement: number;
  paths: number;
  /** ok=正常；caution=回答末尾标注建议线下核实；refuse=未给确定结论 */
  decision: "ok" | "caution" | "refuse" | string;
  thresholds: { caution: number; refuse: number };
  pairwise?: number[];
  points?: string[];
}

/** 缺槽位追问信息（src/fact_slots.next_clarify） */
export interface ClarifyInfo {
  slot: string;
  label: string;
  question: string;
  rounds_used: number;
  budget: number;
}

/** 输出安全闸（src/output_guard.py）的命中摘要 */
export interface GuardAudit {
  hits: number;
  /** 规则名 -> 命中次数 */
  rules: Record<string, number>;
  details: Array<{ rule: string; before: string; after: string }>;
  notice: string;
}

/** 后端把回答里每个条号与本次 search_law 命中做比对的结果 */
export interface CitationAudit {
  total: number;
  verified: number;
  unverified: string[];
  whitelist: string[];
}

/** 计划承诺的工具 vs 实际调用的核对结果（后端 _plan_audit） */
export interface PlanAudit {
  planned: number;
  covered: number;
  uncovered: string[];
  missing_tools: string[];
  complete: boolean;
}

// ---------- 请求 ----------

export async function askQA(
  question: string,
  history: Array<{ role: "user" | "assistant"; content: string }> = []
): Promise<QAResponse> {
  const r = await fetch(`${getApiBase()}/api/qa`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, history }),
  });
  if (!r.ok) throw new Error((await r.json()).detail || "请求失败");
  return r.json();
}

/**
 * SSE 通用读取：POST 后逐帧解析（EventSource 不支持 POST，所以手写解析）。
 * 审查和 Agent 两个流式接口共用这一套，避免各写一份解析逻辑。
 */
async function sseRequest(
  url: string,
  init: RequestInit,
  onFrame: (ev: Record<string, unknown> & { event: string }) => void
): Promise<void> {
  const r = await fetch(url, init);

  if (!r.ok) {
    let detail = "";
    try {
      detail = (await r.json()).detail || "";
    } catch {
      /* 非 JSON 错误体 */
    }
    throw new Error(detail || `请求失败（HTTP ${r.status}）`);
  }
  if (!r.body) throw new Error("当前浏览器不支持流式响应");

  const reader = r.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    // SSE 帧以空行分隔
    let sep: number;
    while ((sep = buf.indexOf("\n\n")) !== -1) {
      const frame = buf.slice(0, sep);
      buf = buf.slice(sep + 2);
      const ev = parseSSEFrame(frame);
      if (ev) onFrame(ev);
    }
  }
}

/**
 * 流式合同审查。
 * @param payload 粘贴正文传 {text}，文件/图片上传传 FormData（含 file 字段）
 * @param path 覆盖接口路径：图片走 /api/review_image
 */
export async function streamReview(
  payload: { text: string } | FormData,
  onEvent: (ev: ReviewStreamEvent) => void,
  signal?: AbortSignal,
  path?: string
): Promise<void> {
  const isForm = payload instanceof FormData;
  const url = `${getApiBase()}${path ?? (isForm ? "/api/review" : "/api/review_text")}`;
  await sseRequest(
    url,
    {
      method: "POST",
      signal,
      ...(isForm
        ? { body: payload }
        : {
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
          }),
    },
    (ev) => onEvent(ev as unknown as ReviewStreamEvent)
  );
}

/**
 * 流式 Agent：逐条推送工具调用/结果，最后逐字输出回答。
 * 前端把 step 事件渲染成「工具调用时间线」，token 事件拼成最终回答。
 */
export async function streamAgent(
  body: { message: string; history?: Array<{ role: "user" | "assistant"; content: string }>; contract_text?: string },
  onEvent: (ev: AgentStreamEvent) => void,
  signal?: AbortSignal
): Promise<void> {
  await sseRequest(
    `${getApiBase()}/api/agent/stream`,
    {
      method: "POST",
      signal,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
    (ev) => onEvent(ev as unknown as AgentStreamEvent)
  );
}

function parseSSEFrame(frame: string): ({ event: string } & Record<string, unknown>) | null {
  let eventName = "";
  let data = "";
  for (const line of frame.split("\n")) {
    if (line.startsWith("event: ")) eventName = line.slice(7).trim();
    else if (line.startsWith("data: ")) data += line.slice(6);
  }
  if (!eventName || !data) return null;
  try {
    return { event: eventName, ...JSON.parse(data) };
  } catch {
    return null;
  }
}

// ---------- 多源事实融合（/api/fuse/*） ----------

/** 一条候选事实的来源标注：哪一路、第几秒、原话、置信度 */
export interface FuseCandidate {
  source_id: string;
  source_label: string;
  kind: "image" | "frame" | "audio" | "text" | string;
  kind_label: string;
  timepoint: number | null;
  quote: string;
  value: string | number;
  display: string;
  confidence: number;
}

export interface FuseSlot {
  key: string;
  label: string;
  /** single=单来源；agreed=多来源一致；conflict=待确认；resolved=已确认；missing=未提及 */
  status: "single" | "agreed" | "conflict" | "resolved" | "missing";
  value: string | number | null;
  display: string | null;
  chosen_source?: string;
  candidates: FuseCandidate[];
  groups?: number;
  rejected?: Array<{ source_id: string; display: string; quote: string }>;
}

export interface FuseConflict {
  slot: string;
  label: string;
  candidates: FuseCandidate[];
  values: string[];
}

export interface FuseSourceInfo {
  id: string;
  kind: string;
  kind_label: string;
  label: string;
  timepoint: number | null;
  chars: number;
  ok: boolean;
  dropped: boolean;
}

export interface FuseTable {
  sources: FuseSourceInfo[];
  slots: FuseSlot[];
  conflicts: FuseConflict[];
  summary: {
    sources: number;
    dropped: number;
    slots: number;
    agreed: number;
    conflicts: number;
    missing: number;
    resolved?: number;
  };
  open_conflicts?: number;
}

export type FuseStreamEvent =
  | { event: "start"; total: number; files: number; transcripts: number }
  | {
      event: "source_start";
      index: number;
      total: number;
      kind: string;
      label: string;
      timepoint: number | null;
    }
  | { event: "source_retry"; index: number; label: string; attempt: number; reason: string }
  | { event: "source_done"; index: number; label: string; chars: number; slots: string[]; ms: number }
  | { event: "source_error"; index: number; label: string; message: string; degraded: boolean }
  | { event: "dedupe"; kept: number; dropped: Array<{ label: string; same_as: string | null }> }
  | { event: "facts"; table: FuseTable }
  | ({ event: "conflict" } & FuseConflict)
  | { event: "done"; summary: FuseTable["summary"]; degraded: boolean; ms: number }
  | { event: "error"; message: string };

/**
 * 多源事实融合：图片/视频帧 + 语音转写文本 + 陈述一次性提交。
 * 逐路进度、冲突、降级都通过 SSE 事件下发（后端 api/fuse_stream.py）。
 */
export async function streamFuse(
  form: FormData,
  onEvent: (ev: FuseStreamEvent) => void,
  signal?: AbortSignal
): Promise<void> {
  await sseRequest(
    `${getApiBase()}/api/fuse/stream`,
    { method: "POST", signal, body: form },
    (ev) => onEvent(ev as unknown as FuseStreamEvent)
  );
}

/** 用户在冲突卡片上点选后写回事实表（后端只接受该槽位真实存在的来源 id） */
export async function resolveFuse(
  table: FuseTable,
  decisions: Record<string, string>
): Promise<{ table: FuseTable; applied: string[]; rejected: Array<{ slot: string; reason: string }> }> {
  const r = await fetch(`${getApiBase()}/api/fuse/resolve`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ table, decisions }),
  });
  if (!r.ok) {
    let detail = "";
    try {
      detail = (await r.json()).detail || "";
    } catch {
      /* 非 JSON 错误体 */
    }
    throw new Error(detail || `确认失败（HTTP ${r.status}）`);
  }
  return r.json();
}

// ---------- 检索可视化（/api/search/viz，只读外露） ----------

export interface SearchVizHit {
  rank: number;
  law_name: string;
  article_no: string;
  text: string;
  /** 重排模型给出的相关度得分（新规注入条目为 0.5 倍 top score） */
  score: number | null;
  /** 关联条文 / 新规适用等来源标记 */
  via: string;
  match_reason: string;
  /** 混合 RRF 召回名次；null 表示该条不是召回阶段进池的（关联条文补充） */
  fused_rank: number | null;
  /** BM25 单路名次；null 表示只有向量一路召回它 */
  bm25_rank: number | null;
  vector_only: boolean;
  /** 命中的问题词在 text 中的位置区间，前端渲染高亮 */
  spans: Array<[number, number]>;
}

export interface SearchViz {
  question: string;
  terms: string[];
  query: {
    original: string;
    /** 口语词典扩展后真正送进检索的 query */
    expanded: string;
    /** 送进交叉重排的视角（原问题 + 高精度扩展） */
    rerank_view: string;
    /** 模型改写分支（仅当口语词典没覆盖时才生成） */
    rewrites: string[];
    covered_by_dict: boolean;
    intents: string[];
    multi: boolean;
    sub_queries: string[];
  };
  hits: SearchVizHit[];
  hit_count: number;
  /** 类案命中：独立索引检索，按来源等级加权排序 */
  cases: SearchVizCase[];
  case_count: number;
}

/** 一条类案：全部字段原文照录自公开发布页，source_url 可逐条回溯核验 */
export interface SearchVizCase {
  id: string;
  title: string;
  case_name: string;
  /** 案号，只从原文裁判结果里抠；公开发布页没写就为空串 */
  case_no: string;
  /** 指导性案例编号，如「指导性案例237号」 */
  case_id_label: string;
  /** 裁判要旨（指导案例取裁判要点，典型案例取典型意义） */
  gist: string;
  gist_section: string;
  result: string;
  year: number | null;
  source_level: "指导案例" | "典型案例" | "地方口径" | string;
  publisher: string;
  batch: string;
  source_url: string;
  /** 交叉重排相关度（0~1） */
  score: number;
  /** 与问题重合的关键词，前端高亮用 */
  matched: string[];
  /** true 表示重排不可用、仅关键词召回，分数不可跨次比较 */
  degraded: boolean;
}

/** 检索过程剖析：改写前后 query、命中层、重排得分、高亮位置 */
export async function fetchSearchViz(question: string, topK = 6): Promise<SearchViz> {
  const r = await fetch(`${getApiBase()}/api/search/viz`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, top_k: topK }),
  });
  if (!r.ok) {
    let detail = "";
    try {
      detail = (await r.json()).detail || "";
    } catch {
      /* 非 JSON 错误体 */
    }
    throw new Error(detail || `检索失败（HTTP ${r.status}）`);
  }
  return r.json();
}

// ---------- 分析回放（/api/replay/*） ----------

/** 一次已保存的分析（只回元数据） */
export interface ReplayRunMeta {
  id: string;
  kind: "agent" | "review" | "fuse" | string;
  label: string;
  created_at: string;
  event_count: number;
}

/** 单次回放：事件流 + 汇总。事件体与 SSE 帧同名（token/step/done…） */
export interface ReplayRun {
  id: string;
  kind: string;
  label: string;
  created_at: string;
  events: Array<{ event: string; [k: string]: unknown }>;
  summary: Record<string, unknown>;
}

export async function saveReplay(
  kind: string,
  label: string,
  events: Array<Record<string, unknown>>,
  summary?: Record<string, unknown> | null
): Promise<{ id: string; event_count: number; created_at: string }> {
  const r = await fetch(`${getApiBase()}/api/replay/save`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kind, label, events, summary: summary ?? null }),
  });
  if (!r.ok) {
    let detail = "";
    try {
      detail = (await r.json()).detail || "";
    } catch {
      /* 非 JSON 错误体 */
    }
    throw new Error(detail || `保存失败（HTTP ${r.status}）`);
  }
  return r.json();
}

export async function listReplays(limit = 20): Promise<ReplayRunMeta[]> {
  const r = await fetch(`${getApiBase()}/api/replay/runs?limit=${limit}`);
  if (!r.ok) throw new Error("回放列表读取失败");
  const data = await r.json();
  return (data.runs ?? []) as ReplayRunMeta[];
}

export async function fetchReplay(runId: string): Promise<ReplayRun> {
  const r = await fetch(`${getApiBase()}/api/replay/runs/${encodeURIComponent(runId)}`);
  if (!r.ok) {
    let detail = "";
    try {
      detail = (await r.json()).detail || "";
    } catch {
      /* 非 JSON 错误体 */
    }
    throw new Error(detail || `回放读取失败（HTTP ${r.status}）`);
  }
  return r.json();
}

// ---------- 工具 ----------

/**
 * 取数失败时的可读错误。kind 用来区分「网络层没连上」与「业务层拒绝」，
 * 界面只展示 message，技术细节（原始异常、HTTP 体）走 console.error。
 */
export class ApiError extends Error {
  kind: "timeout" | "network" | "server" | "business";
  status?: number;

  constructor(kind: ApiError["kind"], message: string, status?: number) {
    super(message);
    this.name = "ApiError";
    this.kind = kind;
    this.status = status;
  }
}

/** 取数默认超时：容器冷启动要十几秒，但不应无限转圈 */
export const REQUEST_TIMEOUT_MS = 20000;

/**
 * 统一的 JSON 取数：网络异常 / 超时 / 非 JSON 响应 / 5xx 都转成人话再抛。
 * 浏览器原文（Failed to fetch、Unexpected token '<'）不再出现在界面上。
 */
export async function requestJson<T>(
  url: string,
  init?: RequestInit,
  timeoutMs = REQUEST_TIMEOUT_MS
): Promise<T> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  // 外部 signal（如组件卸载）也要能中断
  const outer = init?.signal;
  if (outer) {
    if (outer.aborted) ctrl.abort();
    else outer.addEventListener("abort", () => ctrl.abort(), { once: true });
  }

  let r: Response;
  try {
    r = await fetch(url, { ...init, signal: ctrl.signal });
  } catch (e) {
    if (ctrl.signal.aborted) {
      console.error("[api] 请求超时", url, e);
      throw new ApiError("timeout", `请求超时（${Math.round(timeoutMs / 1000)} 秒），请点重试`);
    }
    console.error("[api] 网络请求失败", url, e);
    throw new ApiError("network", "暂时连不上服务，请点重试");
  } finally {
    clearTimeout(timer);
  }

  if (!r.ok) {
    let detail = "";
    try {
      detail = (await r.json()).detail || "";
    } catch (e) {
      console.error("[api] 错误响应不是 JSON", url, r.status, e);
    }
    if (r.status >= 500) throw new ApiError("server", "服务暂时不可用，请稍后点重试", r.status);
    throw new ApiError("business", detail || `请求失败（HTTP ${r.status}）`, r.status);
  }

  try {
    return (await r.json()) as T;
  } catch (e) {
    console.error("[api] 响应不是合法 JSON", url, e);
    throw new ApiError("server", "服务返回异常，请点重试", r.status);
  }
}

export function errMessage(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  // 兼容历史代码里直接 throw new Error("Failed to fetch") 的情况
  const raw = e instanceof Error ? e.message : String(e);
  if (/failed to fetch|networkerror|load failed|fetch failed/i.test(raw)) {
    console.error("[api] 网络层异常", e);
    return "暂时连不上服务，请点重试";
  }
  if (/abort/i.test(raw)) {
    console.error("[api] 请求被中断", e);
    return "请求超时或已取消，请点重试";
  }
  if (/unexpected token|is not valid json|json/i.test(raw)) {
    console.error("[api] 响应解析失败", e);
    return "服务返回异常，请点重试";
  }
  return raw;
}
