"use client";

import { useCallback, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import {
  askQA,
  errMessage,
  saveReplay,
  streamAgent,
  type AgentStreamEvent,
  type CitationAudit,
  type FactAudit,
  type GuardAudit,
  type PlanAudit,
  type UncertaintyAudit,
} from "@/lib/api";
import { ReplayPanel } from "@/components/ReplayPanel";
import { AgentPlan } from "@/components/AgentPlan";
import { AgentAuditPanel } from "@/components/AgentAuditPanel";
import { StructuredAnswer } from "@/components/StructuredAnswer";
import { EvidenceBar } from "@/components/EvidenceBar";
import { RelatedPanel, type RelatedLaw } from "@/components/RelatedPanel";
import { IconRail } from "@/components/agent/IconRail";
import { ResultDetail, argsText, type ToolStep } from "@/components/agent/ToolTrace";
import { AgentTimeline } from "@/components/agent/AgentTimeline";
import { JUDGMENT_CASES, COMMON_DISPUTES, type JudgmentCase } from "@/data/caseRefs";
import { turnCount, useAgentStore } from "@/lib/store";

// 语音模块含浏览器 API 探测，按需要时才下载（代码分割，不进首屏 bundle）。
const VoiceInput = dynamic(
  () => import("@/components/VoiceInput").then((m) => m.VoiceInput),
  { ssr: false }
);
const SpeakButton = dynamic(
  () => import("@/components/VoiceInput").then((m) => m.SpeakButton),
  { ssr: false }
);

/** 后端领域前置判定的结果（进入工具循环之前就推过来） */
interface DomainState {
  in_domain: boolean;
  topic: string;
  notice: string;
}

const EXAMPLES = [
  "我在公司干了3年，月薪8000，昨天突然被辞退，能拿多少钱？",
  "公司让我周末加班不给加班费，合法吗？",
  "试用期最长可以约定多久？",
  "公司不给我交社保，说折成工资发，行吗？",
  "竞业限制的补偿一般给多少？",
  "仲裁时效从哪天开始算？",
];

/** 争议类型关键词 -> 用于把用户问题闭集匹配到类案库（不靠模型，零幻觉） */
const CASE_KEYWORDS: Record<string, string[]> = {
  违法解除: ["违法解除", "辞退", "开除", "解除", "2N", "赔偿金", "炒鱿鱼", "被开"],
  经济补偿: ["经济补偿", "补偿金", "裁员", "协商解除", "不续签", "终止"],
  试用期: ["试用期"],
  放弃社保: ["社保", "放弃社保", "补缴", "不交社保"],
  加班费: ["加班", "加班费", "延时", "休息日"],
  竞业限制: ["竞业", "竞业限制"],
  二倍工资: ["二倍工资", "未签合同", "没签合同", "不签合同", "书面合同"],
  工伤: ["工伤", "工伤认定", "伤残"],
  女职工三期: ["孕期", "产期", "哺乳", "三期", "怀孕", "生育", "产假"],
};

/** 按问题关键词闭集匹配类案，最多返回 3 条；一条都不命中则不展示（右侧资料栏仍可按类浏览全部） */
function matchCases(question: string): JudgmentCase[] {
  const q = question.toLowerCase();
  const hits = JUDGMENT_CASES.filter((c) =>
    (CASE_KEYWORDS[c.category] ?? []).some((k) => q.includes(k.toLowerCase()))
  );
  return hits.slice(0, 3);
}

export default function AgentPage() {
  const [input, setInput] = useState("");
  const [steps, setSteps] = useState<ToolStep[]>([]);
  const [answer, setAnswer] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [rounds, setRounds] = useState(0);
  const [expanded, setExpanded] = useState<number | null>(null);
  const [plan, setPlan] = useState<{ goal: string; steps: string[] } | null>(null);
  const [laws, setLaws] = useState<RelatedLaw[]>([]);
  const [citationAudit, setCitationAudit] = useState<CitationAudit | null>(null);
  const [guardAudit, setGuardAudit] = useState<GuardAudit | null>(null);
  // 多路径结论一致度：只来自后端 uncertainty 事件/ done 字段，缺失时不渲染
  const [uncertainty, setUncertainty] = useState<UncertaintyAudit | null>(null);
  // 回答里被标注为「相关条文（未核验）」的条号（本次检索白名单外），证据条上计数
  const [unverifiedArticles, setUnverifiedArticles] = useState<string[]>([]);
  // 证据条用的耗时：从请求发出到 done 事件到达，由前端计时（后端 done 不带耗时字段）
  const [elapsedMs, setElapsedMs] = useState(0);
  const startedAtRef = useRef(0);
  // 回放：原样留存本次事件流，保存后交给 ReplayPanel 重播
  const eventsRef = useRef<Array<Record<string, unknown>>>([]);
  const [replayOpen, setReplayOpen] = useState(false);
  const [savedRunId, setSavedRunId] = useState<string | null>(null);
  const [savingReplay, setSavingReplay] = useState(false);
  const [replayError, setReplayError] = useState("");
  const [planAudit, setPlanAudit] = useState<PlanAudit | null>(null);
  const [factAudit, setFactAudit] = useState<FactAudit | null>(null);
  const [factBlocks, setFactBlocks] = useState(0);
  const [repairReasons, setRepairReasons] = useState<string[]>([]);
  const [panelOpen, setPanelOpen] = useState(true);
  const [processOpen, setProcessOpen] = useState(false);
  const [lastQuestion, setLastQuestion] = useState("");
  const [domain, setDomain] = useState<DomainState | null>(null);
  // 模式：deep=工具链+资料栏（默认，功能最全）；quick=单次检索快答，不进工具链、不渲染执行过程
  const [mode, setMode] = useState<"deep" | "quick">("deep");
  const abortRef = useRef<AbortController | null>(null);
  // 对话历史存在 Zustand（sessionStorage 持久化），刷新后多轮事实继承不丢。
  // 发送时用 getState() 取快照，避免流式更新污染本轮请求。
  const history = useAgentStore((s) => s.history);

  const completedCount = useMemo(() => steps.filter((s) => s.status === "done").length, [steps]);
  const speakText = useMemo(() => answer.replace(/\*\*/g, ""), [answer]);
  // 时间线面板数据：把流式事件映射成「理解→规划→执行→输出」四阶段
  const timelineData = useMemo(() => ({
    domain,
    factAudit,
    plan,
    steps,
    citationAudit,
    planAudit,
    rounds,
    repairReasons,
    answerLength: answer.length,
    loading,
  }), [domain, factAudit, plan, steps, citationAudit, planAudit, rounds, repairReasons, answer, loading]);
  // 领域外不产生任何类案：后端短路、前端也强制清空，避免挂着不相关的劳动法判例。
  const outOfDomain = domain?.in_domain === false;
  // 一旦提问就进入「提问后」形态：领域外短路时回答很短甚至只有提示，
  // 右栏也必须保持 0 资料，不能因为 answer 为空又跳回首屏的常见争议。
  const hasAsked = Boolean(lastQuestion);
  // 回答产出后闭集匹配类案，展示在右侧资料栏（不靠模型，零幻觉）
  const relatedCases = useMemo(
    () => (answer && lastQuestion && !outOfDomain ? matchCases(lastQuestion) : []),
    [answer, lastQuestion, outOfDomain]
  );

  /** 每次检索命中都累加进右侧资料栏（去重），只收真实工具返回值 */
  const collectLaws = useCallback((result?: Record<string, unknown>) => {
    const arts = (result?.articles as Array<{ law: string; article: string; text: string; via?: string; match_reason?: string }>) ?? [];
    if (!arts.length) return;
    setLaws((prev) => {
      const seen = new Set(prev.map((l) => `${l.law}-${l.article}`));
      const next = [...prev];
      for (const a of arts) {
        const k = `${a.law}-${a.article}`;
        if (!seen.has(k)) {
          seen.add(k);
          next.push({ law: a.law, article: a.article, text: a.text, via: a.via ?? "", match_reason: a.match_reason ?? "" });
        }
      }
      return next;
    });
  }, []);

  const run = useCallback(async (msg: string) => {
    if (!msg.trim()) return;
    setLoading(true);
    setSteps([]);
    setAnswer("");
    setError("");
    setRounds(0);
    setExpanded(null);
    setPlan(null);
    setLaws([]);
    setCitationAudit(null);
    setPlanAudit(null);
    setFactAudit(null);
    setFactBlocks(0);
    setRepairReasons([]);
    setGuardAudit(null);
    setUnverifiedArticles([]);
    setDomain(null);
    setUncertainty(null);
    setLastQuestion(msg);
    setInput("");
    setProcessOpen(false);
    setElapsedMs(0);
    startedAtRef.current = Date.now();
    eventsRef.current = [];
    setSavedRunId(null);
    setReplayError("");

    // 快问答与深分析共用同一份历史快照；后端靠它做多轮事实继承。
    const historySnapshot = [...useAgentStore.getState().history];

    // 快速问答：单次检索 + 单次生成，不进工具链，也不渲染「执行过程」时间线。
    if (mode === "quick") {
      try {
        const data = await askQA(msg, historySnapshot);
        setAnswer(data.answer);
        setLaws(
          (data.sources ?? []).map((s) => ({
            law: s.law_name,
            article: s.article_no,
            text: s.text ?? "",
            via: s.via ?? "",
            match_reason: s.match_reason ?? "",
          }))
        );
        if (data.in_domain === false) {
          setDomain({ in_domain: false, topic: data.topic ?? "", notice: data.notice ?? "" });
        } else {
          // 快问答与深分析共用同一套引用核验字段（后端 src/citation.py），
          // 证据条照常显示「已核验 X/Y」与「未核验 N 条」。
          setCitationAudit(data.citation_audit ?? null);
          setUnverifiedArticles(data.unverified_articles ?? []);
          setGuardAudit(data.guard_audit ?? null);
        }
        const { appendTurn } = useAgentStore.getState();
        appendTurn({ role: "user", content: msg });
        appendTurn({ role: "assistant", content: data.answer });
      } catch (e) {
        setError(errMessage(e));
      } finally {
        setLoading(false);
      }
      return;
    }

    const ac = new AbortController();
    abortRef.current = ac;

    // 规划阶段自动展开「执行过程」，让评委/用户实时看到 Agent 在做什么，
    // 避免首字延迟期间页面像「卡死」（对应教师提出的技术风险点）。答完后再收起。
    setProcessOpen(true);

    let finalAnswer = "";
    let streamFailed = false;
    try {
      await streamAgent({ message: msg, history: historySnapshot }, (ev: AgentStreamEvent) => {
        // 原样留存事件流，供「保存并回放」使用（回放不重跑模型，见 components/ReplayPanel.tsx）
        eventsRef.current.push(ev as unknown as Record<string, unknown>);
        switch (ev.event) {
          case "domain":
            setDomain({
              in_domain: ev.in_domain,
              topic: ev.topic,
              notice: ev.notice,
            });
            // 领域外后端短路，不会推 plan/step，无需展开「执行过程」
            if (!ev.in_domain) setProcessOpen(false);
            break;
          case "facts":
            setFactAudit(ev);
            break;
          case "plan":
            setPlan({ goal: ev.goal, steps: ev.steps });
            break;
          case "step":
            if (ev.kind === "tool_call") {
              setSteps((prev) => [
                ...prev,
                { tool: ev.tool, label: ev.label, args: ev.args, status: "running" },
              ]);
            } else {
              if (ev.tool === "search_law" || ev.tool === "assess_employment_relation") {
                collectLaws(ev.result);
              }
              setSteps((prev) => {
                const next = [...prev];
                for (let i = next.length - 1; i >= 0; i--) {
                  if (next[i].tool === ev.tool && next[i].status === "running") {
                    next[i] = { ...next[i], detail: ev.detail, result: ev.result, status: "done" };
                    break;
                  }
                }
                return next;
              });
            }
            break;
          case "token":
            finalAnswer += ev.text;
            setAnswer((prev) => prev + ev.text);
            break;
          case "repair":
            setRepairReasons(ev.reasons);
            break;
          case "uncertainty":
            setUncertainty(ev);
            break;
          case "done":
            setRounds(ev.rounds);
            setCitationAudit(ev.citation_audit ?? null);
            setPlanAudit(ev.plan_audit ?? null);
            setGuardAudit(ev.guard_audit ?? null);
            setUnverifiedArticles(ev.unverified_articles ?? []);
            setUncertainty(ev.uncertainty ?? null);
            if (ev.fact_audit) setFactAudit(ev.fact_audit);
            setFactBlocks(ev.fact_blocks ?? 0);
            if (startedAtRef.current) setElapsedMs(Date.now() - startedAtRef.current);
            break;
          case "error":
            streamFailed = true;
            setError(ev.message);
            break;
        }
      }, ac.signal);
      if (!streamFailed && finalAnswer.trim()) {
        const { appendTurn } = useAgentStore.getState();
        appendTurn({ role: "user", content: msg });
        appendTurn({ role: "assistant", content: finalAnswer });
      }
    } catch (e) {
      setError(errMessage(e));
    } finally {
      setLoading(false);
      abortRef.current = null;
    }
  }, [collectLaws, mode]);

  const newChat = useCallback(() => {
    abortRef.current?.abort();
    useAgentStore.getState().clearHistory();
    setInput(""); setSteps([]); setAnswer(""); setError(""); setRounds(0);
    setExpanded(null); setPlan(null); setLaws([]); setCitationAudit(null); setLastQuestion("");
    setPlanAudit(null); setFactAudit(null); setFactBlocks(0); setRepairReasons([]);
    setGuardAudit(null);
    setUncertainty(null);
    setUnverifiedArticles([]);
    setDomain(null); setProcessOpen(false); setLoading(false);
  }, []);

  const askExample = useCallback((q: string) => { void run(q); }, [run]);

  /** 保存本次分析的事件流（不存原始合同文本，后端会再洗一遍）并打开回放面板 */
  const saveAndReplay = useCallback(async () => {
    if (eventsRef.current.length === 0) return;
    setSavingReplay(true);
    setReplayError("");
    try {
      const res = await saveReplay("agent", lastQuestion || "一次助手分析", eventsRef.current, {
        tools_used: steps.filter((s) => s.status === "done").map((s) => s.tool),
        rounds,
        citation_audit: citationAudit ?? null,
        plan_audit: planAudit ?? null,
        fact_blocks: factBlocks,
        guard_audit: guardAudit ?? null,
        elapsed_ms: elapsedMs,
      });
      setSavedRunId(res.id);
      setReplayOpen(true);
    } catch (e) {
      setReplayError(errMessage(e));
    } finally {
      setSavingReplay(false);
    }
  }, [lastQuestion, steps, rounds, citationAudit, planAudit, factBlocks, guardAudit, elapsedMs]);

  return (
    <div className="flex min-h-[calc(100vh-3.5rem)] bg-white">
      <IconRail onNew={newChat} onTogglePanel={() => setPanelOpen(!panelOpen)} panelOpen={panelOpen} />

      {/* 主区：顶栏 + 结构化回答 + 底部输入框 */}
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex h-12 shrink-0 items-center gap-3 border-b border-slate-200 px-4">
          <button onClick={newChat} className="flex items-center gap-1.5 text-[12px] text-slate-500 hover:text-brand">
            <span className="text-sm leading-none">＋</span> 新建对话
          </button>
          <span className="h-4 w-px bg-slate-200" />
          <div className="flex flex-1 items-center justify-center">
            <div className="inline-flex rounded-lg border border-slate-200 p-0.5 text-[12px]">
              <button onClick={() => setMode("deep")}
                className={`rounded-md px-2.5 py-1 transition-colors ${mode === "deep" ? "bg-brand text-white" : "text-slate-500 hover:text-brand"}`}>
                深度分析
              </button>
              <button onClick={() => setMode("quick")}
                className={`rounded-md px-2.5 py-1 transition-colors ${mode === "quick" ? "bg-brand text-white" : "text-slate-500 hover:text-brand"}`}>
                快速问答
              </button>
            </div>
          </div>
          <span className="hidden text-[11px] text-slate-400 sm:inline">14 部法规 · 678 条原文</span>
          {turnCount(history) > 0 && (
            <span
              title="对话历史存在 sessionStorage，刷新后仍可继续追问；点「新建对话」清空"
              className="hidden rounded-md bg-emerald-50 px-2 py-1 text-[10px] font-medium text-emerald-700 md:inline"
            >
              已保留 {turnCount(history)} 轮上下文
            </span>
          )}
          <button onClick={() => setPanelOpen(!panelOpen)}
            className="rounded-lg border border-slate-200 px-2.5 py-1 text-[11px] text-slate-600 hover:border-brand hover:text-brand">
            {panelOpen ? "收起资料" : "相关资料"}
          </button>
        </div>

        {/* 内容滚动区 */}
        <div className="flex-1 overflow-y-auto">
          <div className="mx-auto max-w-3xl px-5 py-6">
            {/* 未提问时：常见争议卡铺满首屏，页面不空 */}
            {!answer && !loading && (
              <div>
                <div className="text-[20px] font-semibold tracking-tight text-slate-900">
                  说出你的情况，我帮你查依据、算金额
                </div>
                <p className="mt-2 text-[13px] leading-relaxed text-slate-500">
                  Agent 会自主决定查哪条法条、要不要算赔偿，并把每一步摊开给你核验。
                  每条结论都限定在检索到的法条内，摘录与原文逐字比对。
                </p>
                <div className="mt-3 inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-3 py-1 text-[11px] text-slate-500">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                  聚焦劳动法领域；其他法律问题仅提供常识性说明，不构成法律意见
                </div>
                <div className="mt-5 text-[12px] font-medium text-slate-500">常见劳动争议</div>
                <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {COMMON_DISPUTES.slice(0, 6).map((d) => (
                    <button key={d.id} onClick={() => askExample(d.question)}
                      className="rounded-xl border border-slate-200 bg-white p-3 text-left transition-all hover:border-brand/40 hover:shadow-sm">
                      <span className="rounded bg-blue-50 px-1.5 py-0.5 text-[10px] font-medium text-blue-700">{d.category}</span>
                      <div className="mt-2 text-[12.5px] leading-snug text-slate-700">{d.question}</div>
                    </button>
                  ))}
                </div>
                <div className="mt-3 text-[10px] leading-relaxed text-slate-400">
                  以上题目来自本项目自建 40 题口语化评测集，可用仓库脚本复现；不是裁判案例。
                </div>
              </div>
            )}

            {/* 用户问题回显 */}
            {lastQuestion && (answer || loading) && (
              <div className="mb-5 flex justify-end">
                <div className="max-w-[85%] rounded-2xl rounded-tr-sm bg-brand px-4 py-2.5 text-[13px] leading-relaxed text-white">
                  {lastQuestion}
                </div>
              </div>
            )}

            {/* Agent 思考时间线：四阶段总览，流式实时更新 */}
            {(plan || steps.length > 0 || loading) && !outOfDomain && mode === "deep" && (
              <div className="mb-5">
                <AgentTimeline data={timelineData} />
              </div>
            )}

            {/* 领域边界提示：必须在回答之前出现，明确说明「这不是劳动关系领域」 */}
            {outOfDomain && (
              <div className="mb-5 rounded-2xl border border-amber-300 bg-amber-50 p-4">
                <div className="flex items-start gap-2.5">
                  <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-amber-200 text-[13px] font-semibold text-amber-800">
                    !
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="text-[14px] font-semibold text-amber-900">
                      这个问题不属于劳动关系领域
                      {domain?.topic && (
                        <span className="ml-1.5 rounded-md bg-amber-200/70 px-1.5 py-0.5 text-[11px] font-medium text-amber-800 align-middle">
                          识别为「{domain.topic}」
                        </span>
                      )}
                    </div>
                    <p className="mt-2 text-[12.5px] leading-relaxed text-amber-800">
                      {domain?.notice ||
                        "本助手只覆盖劳动关系相关的 14 部法规、678 条原文，不对领域外问题提供法律分析、法条引用或类案，也不构成法律意见。"}
                    </p>
                    <div className="mt-2.5 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-amber-700/90">
                      <span>本次不检索法条</span>
                      <span>·</span>
                      <span>不生成类案</span>
                      <span>·</span>
                      <span>不调用计算/审查工具</span>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* 执行过程：默认收起，点开看完整计划与工具时间线 */}
            {(plan || steps.length > 0 || factAudit) && (
              <div className="mb-5 rounded-xl border border-slate-200 bg-white">
                <button onClick={() => setProcessOpen(!processOpen)}
                  className="flex w-full items-center gap-2 px-3.5 py-2.5 text-left">
                  <span className="text-[12px] text-slate-500">{processOpen ? "▾" : "▸"}</span>
                  <span className="text-[12px] font-medium text-slate-600">执行过程</span>
                  <span className="ml-auto text-[11px] text-slate-400">
                    {planAudit && planAudit.planned > 0
                      ? `计划核对 ${planAudit.covered}/${planAudit.planned} · `
                      : ""}
                    {repairReasons.length > 0 ? "已自修复 · " : ""}
                    {rounds > 0 ? `${rounds} 轮决策 · ` : ""}
                    {steps.length > 0 ? `${completedCount}/${steps.length} 个工具已有结果` : "无工具调用"}
                  </span>
                </button>

                {processOpen && (
                  <div className="border-t border-slate-100 px-3.5 py-3">
                    <div className="mb-3">
                      <AgentAuditPanel
                        factAudit={factAudit}
                        planAudit={planAudit}
                        citationAudit={citationAudit}
                        steps={steps}
                        factBlocks={factBlocks}
                      />
                    </div>
                    {repairReasons.length > 0 && (
                      <div className="mb-3 rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-[11px] leading-relaxed text-amber-800">
                        <div className="font-medium">执行核对发现缺口，已自动补调工具（1 次）</div>
                        <ul className="mt-1 list-inside list-disc">
                          {repairReasons.map((r, i) => <li key={i}>{r}</li>)}
                        </ul>
                      </div>
                    )}
                    {plan && <AgentPlan goal={plan.goal} steps={plan.steps} />}
                    <div className="mt-3 space-y-3">
                      {steps.map((s, i) => (
                        <div key={i} className="flex gap-3">
                          <div className="flex flex-col items-center">
                            <div className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-xs font-medium ${
                              s.result?.fact_check === "blocked"
                                ? "bg-amber-50 text-amber-700"
                                : s.status === "done"
                                  ? "bg-emerald-50 text-emerald-600"
                                  : "bg-brand/10 text-brand"
                            }`}>
                              {s.result?.fact_check === "blocked" ? "!" : s.status === "done" ? "✓" : "…"}
                            </div>
                            {i < steps.length - 1 && <div className="mt-1 w-px flex-1 bg-slate-200" />}
                          </div>
                          <div className="flex-1 pb-1">
                            <div className="flex flex-wrap items-baseline gap-2">
                              <span className="text-[13px] font-medium text-slate-800">{s.label}</span>
                              <code className="rounded bg-slate-50 px-1.5 py-0.5 text-[10px] text-slate-500">{s.tool}</code>
                              {s.result && (
                                <button onClick={() => setExpanded(expanded === i ? null : i)}
                                  className="ml-auto text-[11px] text-brand hover:underline">
                                  {expanded === i ? "收起" : "查看详情"}
                                </button>
                              )}
                            </div>
                            {s.args && <div className="mt-1 text-[11px] text-slate-500">入参：{argsText(s.tool, s.args)}</div>}
                            {s.detail && (
                              <div className={`mt-1.5 rounded-lg px-3 py-2 text-[11px] ${
                                s.result?.fact_check === "blocked"
                                  ? "bg-amber-50 text-amber-800"
                                  : s.status === "done"
                                    ? "bg-emerald-50/60 text-emerald-800"
                                    : "bg-slate-50 text-slate-600"
                              }`}>{s.detail}</div>
                            )}
                            {s.result && (s.result.fact_warnings as string[] | undefined)?.length ? (
                              <div className="mt-2 rounded-lg border border-amber-200 bg-amber-50 p-2.5">
                                <div className="text-[11px] font-medium text-amber-800">事实核对：以下内容你的原话里没有提到</div>
                                <ul className="mt-1 list-inside list-disc text-[11px] text-amber-700">
                                  {(s.result.fact_warnings as string[]).map((w, k) => <li key={k}>{w}</li>)}
                                </ul>
                              </div>
                            ) : null}
                            {expanded === i && <ResultDetail step={s} />}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}

            {error && (
              <div className="mb-4 rounded-xl border border-red-200 bg-red-50 p-4 text-[13px] text-red-700">{error}</div>
            )}

            {/* 结构化回答 */}
            {(answer || (loading && steps.some((s) => s.status === "done"))) && (
              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="mb-4 flex items-center justify-between border-b border-slate-100 pb-3">
                  <div className="text-[12px] font-medium text-slate-500">
                    {outOfDomain ? "常识性提示（不构成法律意见）" : "回答"}
                  </div>
                  {!loading && (
                    <button
                      type="button"
                      data-testid="save-replay"
                      onClick={() => void saveAndReplay()}
                      disabled={savingReplay || !answer.trim()}
                      className="rounded-lg border border-slate-200 px-2 py-1 text-[11px] text-slate-600 hover:bg-slate-50 disabled:opacity-40"
                    >
                      {savingReplay ? "保存中…" : "保存并回放"}
                    </button>
                  )}
                  {replayError && (
                    <span className="text-[11px] text-red-600">{replayError}</span>
                  )}
                  {!loading && <SpeakButton text={speakText} />}
                </div>
                {/* 统一证据条：数字全部来自 done 事件（引用/计划/事实闸/安全闸）与前端计时 */}
                {!outOfDomain && (
                  <EvidenceBar
                    className="mb-3"
                    citation={
                      citationAudit
                        ? { verified: citationAudit.verified, total: citationAudit.total }
                        : null
                    }
                    plan={
                      planAudit && planAudit.planned > 0
                        ? { covered: planAudit.covered, planned: planAudit.planned }
                        : null
                    }
                    factBlocks={loading ? null : factBlocks}
                    tools={{ used: completedCount, rounds: rounds || undefined }}
                    durationMs={!loading ? elapsedMs : null}
                    guardHits={guardAudit ? guardAudit.hits : null}
                    uncertainty={!loading ? uncertainty : null}
                    extra={
                      unverifiedArticles.length > 0
                        ? [
                            {
                              key: "unverified",
                              label: "未核验条号",
                              value: `${unverifiedArticles.length} 条`,
                              tone: "warn" as const,
                            },
                          ]
                        : []
                    }
                  />
                )}
                {/* 领域外只给固定常识性说明，用普通段落，不套「核心结论/法律分析/行动建议」卡片 */}
                {outOfDomain ? (
                  <div className="whitespace-pre-line text-[13px] leading-[1.9] text-slate-700">
                    {answer}
                  </div>
                ) : (
                  <StructuredAnswer
                    text={answer}
                    streaming={loading}
                    onLawClick={() => setPanelOpen(true)}
                    verifiedArticles={laws.map((l) => l.article)}
                  />
                )}
                {loading && !answer && !outOfDomain && (
                  <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                    <div className="flex items-center gap-2 text-[12px] font-medium text-slate-500">
                      <span className="inline-block h-3 w-3 animate-spin rounded-full border-2 border-slate-300 border-t-brand" />
                      {plan ? "正在规划解决方案…" : "正在理解你的情况…"}
                    </div>
                    {plan && (
                      <div className="mt-3 space-y-1.5">
                        <div className="text-[12px] text-slate-600">目标：{plan.goal}</div>
                        {plan.steps.map((s, i) => (
                          <div key={i} className="flex items-center gap-2 text-[12px] text-slate-500">
                            <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-slate-300" />
                            {s}
                          </div>
                        ))}
                      </div>
                    )}
                    <div className="mt-4 space-y-2">
                      <div className="h-3 w-3/4 animate-pulse rounded bg-slate-100" />
                      <div className="h-3 w-2/3 animate-pulse rounded bg-slate-100" />
                      <div className="h-3 w-1/2 animate-pulse rounded bg-slate-100" />
                    </div>
                  </div>
                )}
                {guardAudit && guardAudit.hits > 0 && !loading && (
                  <div className="mt-4 rounded-lg border border-sky-200 bg-sky-50 p-3 text-[11px] leading-relaxed text-sky-900">
                    <div className="font-medium">
                      输出安全闸 · 已改写 {guardAudit.hits} 处绝对化或越界表述
                    </div>
                    <div className="mt-1 text-[10.5px] opacity-80">
                      命中规则：
                      {Object.entries(guardAudit.rules).map(([k, v]) => `${k}×${v}`).join("、")}。
                      原文中的「保证胜诉 / 一定能拿 N 万 / 肯定归你」等已换成带限定的表述。
                    </div>
                  </div>
                )}
                {citationAudit && !loading && citationAudit.total > 0 && (
                  <div className={`mt-4 rounded-lg border p-3 text-[11px] leading-relaxed ${
                    citationAudit.unverified.length === 0
                      ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                      : "border-amber-200 bg-amber-50 text-amber-800"
                  }`}>
                    <div className="font-medium">
                      引用核验 · 回答中出现 {citationAudit.total} 处条号，
                      {citationAudit.verified} 处命中本次检索
                      {citationAudit.unverified.length > 0
                        ? `，${citationAudit.total - citationAudit.verified} 处未核验`
                        : "，全部可核验"}
                    </div>
                    <div className="mt-1 text-[10.5px] opacity-80">
                      本次可用条号：{citationAudit.whitelist.join("、") || "（本次未检索法条）"}
                    </div>
                    {citationAudit.unverified.length > 0 && (
                      <div className="mt-1 text-[10.5px]">
                        未核验条号已在正文中标注 ⚠：{citationAudit.unverified.join("、")}。
                        这些条号不在本次检索结果内，请勿作为依据引用。
                      </div>
                    )}
                  </div>
                )}
                <div className="mt-5 border-t border-slate-100 pt-2.5 text-[10px] text-slate-400">
                  本回答由 AI 辅助生成，仅供学习研究，不构成法律意见
                </div>
              </div>
            )}
          </div>
        </div>

        {/* 底部固定输入区 */}
        <div className="shrink-0 border-t border-slate-200 bg-white/95 px-4 py-3 backdrop-blur">
          <div className="mx-auto max-w-3xl">
            <div className="flex items-end gap-2 rounded-2xl border border-slate-300 bg-white p-2.5 shadow-sm focus-within:border-brand/50">
              <textarea value={input} onChange={(e) => setInput(e.target.value)} rows={2}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    void run(input);
                  }
                }}
                placeholder="输入需求，我会自主匹配法条、计算金额并给出依据…"
                className="min-h-[44px] flex-1 resize-none border-0 bg-transparent px-2 py-1 text-[13px] leading-relaxed outline-none placeholder:text-slate-400" />
              <VoiceInput onText={(t) => setInput((prev) => (prev ? `${prev} ${t}` : t))} disabled={loading} />
              <button onClick={() => void run(input)} disabled={loading || !input.trim()}
                aria-label="发送"
                className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-brand text-white hover:opacity-90 disabled:opacity-40">
                <span className="text-sm leading-none">↑</span>
              </button>
            </div>
            <div className="mt-2 flex flex-wrap items-center gap-1.5">
              <span className="rounded-md bg-slate-100 px-2 py-1 text-[10px] text-slate-500">Agent 工具循环</span>
              <span className="rounded-md bg-slate-100 px-2 py-1 text-[10px] text-slate-500">多轮事实继承</span>
              <span className="rounded-md bg-slate-100 px-2 py-1 text-[10px] text-slate-500">用工关系认定</span>
              <span className="rounded-md bg-slate-100 px-2 py-1 text-[10px] text-slate-500">计算前防猜数</span>
              <span className="rounded-md bg-slate-100 px-2 py-1 text-[10px] text-slate-500">闭集引用</span>
              <span className="rounded-md bg-slate-100 px-2 py-1 text-[10px] text-slate-500">逐字核验</span>
              <span className="ml-auto text-[10px] text-slate-400">Enter 发送 · Shift+Enter 换行</span>
            </div>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {EXAMPLES.slice(0, 3).map((e) => (
                <button key={e} onClick={() => setInput(e)}
                  className="truncate rounded-full border border-slate-200 px-2.5 py-1 text-[10px] text-slate-500 hover:border-brand hover:text-brand">
                  {e.length > 22 ? `${e.slice(0, 22)}…` : e}
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* 右侧相关资料栏 */}
      {panelOpen && (
        <div className="hidden h-[calc(100vh-3.5rem)] w-[330px] shrink-0 lg:block xl:w-[360px]">
          <RelatedPanel
            laws={laws}
            onAsk={askExample}
            onClose={() => setPanelOpen(false)}
            hasAsked={hasAsked}
            inDomain={!outOfDomain}
            topic={domain?.topic ?? ""}
            question={lastQuestion}
            relatedCases={relatedCases}
          />
        </div>
      )}

      {/* 分析回放：只重播已保存的事件，不重新调用模型 */}
      <ReplayPanel
        open={replayOpen}
        onClose={() => setReplayOpen(false)}
        initialRunId={savedRunId}
      />
    </div>
  );
}
