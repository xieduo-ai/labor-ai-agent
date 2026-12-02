"use client";

import { useMemo } from "react";
import type { ToolStep } from "./ToolTrace";
import type { CitationAudit, FactAudit, PlanAudit } from "@/lib/api";

export interface TimelineData {
  domain: { in_domain: boolean; topic: string; notice: string } | null;
  factAudit: FactAudit | null;
  plan: { goal: string; steps: string[] } | null;
  steps: ToolStep[];
  citationAudit: CitationAudit | null;
  planAudit: PlanAudit | null;
  rounds: number;
  repairReasons: string[];
  answerLength: number;
  loading: boolean;
}

type StageKey = "understand" | "plan" | "execute" | "output";

interface StageState {
  key: StageKey;
  label: string;
  icon: string;
  status: "pending" | "active" | "done" | "skipped";
  detail: string;
  items: Array<{ label: string; status: "ok" | "warn" | "info" }>;
}

export function AgentTimeline({ data }: { data: TimelineData }) {
  const stages = useMemo<StageState[]>(() => {
    const { domain, factAudit, plan, steps, citationAudit, planAudit, repairReasons, answerLength, loading } = data;

    // 执行阶段按工具类型分组
    const searchSteps = steps.filter((s) => s.tool === "search_law");
    const calcSteps = steps.filter((s) => s.tool === "calc_compensation");
    const reviewSteps = steps.filter((s) => s.tool === "review_contract" || s.tool === "assess_employment_relation");
    const draftSteps = steps.filter((s) => s.tool === "draft_arbitration_letter");

    const anyRunning = steps.some((s) => s.status === "running");
    const allDone = steps.length > 0 && !anyRunning;

    const st: StageState[] = [
      {
        key: "understand",
        label: "理解",
        icon: "🧠",
        status: domain === null ? "pending" : !domain.in_domain ? "skipped" : factAudit ? "done" : "active",
        detail: !domain
          ? "等待输入"
          : !domain.in_domain
            ? `领域外：${domain.topic}`
            : factAudit
              ? `提取 ${factAudit.known.length} 项事实要素`
              : "正在识别劳动关系要素…",
        items: domain
          ? [
              { label: `领域：${domain.in_domain ? "劳动法" : domain.topic || "其他"}`, status: "ok" },
              ...(factAudit?.known ?? []).map((f: string) => ({ label: f, status: "info" as const })),
            ]
          : [],
      },
      {
        key: "plan",
        label: "规划",
        icon: "📋",
        status: plan === null ? "pending" : planAudit ? "done" : "active",
        detail: plan
          ? planAudit
            ? `计划核对 ${planAudit.covered}/${planAudit.planned}`
            : `目标：${plan.goal.slice(0, 30)}${plan.goal.length > 30 ? "…" : ""}`
          : "生成解决目标…",
        items: plan?.steps.map((s) => ({ label: s, status: "info" as const })) ?? [],
      },
      {
        key: "execute",
        label: "执行",
        icon: "🔧",
        status: steps.length === 0 ? "pending" : anyRunning ? "active" : "done",
        detail: steps.length === 0
          ? "调用工具链…"
          : `${steps.filter((s) => s.status === "done").length}/${steps.length} 个工具完成`,
        items: [
          ...(searchSteps.length ? [{ label: `检索法条 ×${searchSteps.length}`, status: "ok" as const }] : []),
          ...(calcSteps.length ? [{ label: `金额计算 ×${calcSteps.length}`, status: "ok" as const }] : []),
          ...(reviewSteps.length ? [{ label: `风险审查 ×${reviewSteps.length}`, status: "ok" as const }] : []),
          ...(draftSteps.length ? [{ label: `文书起草 ×${draftSteps.length}`, status: "ok" as const }] : []),
          ...(repairReasons.length ? [{ label: `自修复 ×${repairReasons.length}`, status: "warn" as const }] : []),
        ],
      },
      {
        key: "output",
        label: "输出",
        icon: "📄",
        status: answerLength === 0 ? "pending" : citationAudit ? "done" : loading ? "active" : "done",
        detail: answerLength === 0
          ? "生成回答…"
          : citationAudit
            ? `引用核验 ${citationAudit.verified}/${citationAudit.total}`
            : "流式输出中…",
        items: [
          { label: `${answerLength} 字回答`, status: "info" as const },
          ...(citationAudit?.unverified.length
            ? [{ label: `${citationAudit.unverified.length} 处未核验`, status: "warn" as const }]
            : []),
        ],
      },
    ];

    return st;
  }, [data]);

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4">
      <div className="mb-3 flex items-center justify-between">
        <div className="text-[13px] font-semibold text-slate-800">Agent 思考时间线</div>
        <div className="text-[10px] text-slate-400">四阶段 · 可追溯</div>
      </div>

      <div className="grid grid-cols-4 gap-2">
        {stages.map((s, i) => (
          <div key={s.key} className="relative">
            {/* 连接线 */}
            {i < stages.length - 1 && (
              <div className={`absolute left-[calc(50%+16px)] top-5 h-0.5 w-[calc(100%-32px)] ${
                s.status === "done" ? "bg-emerald-300" : "bg-slate-200"
              }`} />
            )}

            <div className="flex flex-col items-center text-center">
              <div className={`flex h-10 w-10 items-center justify-center rounded-full border-2 text-[16px] ${
                s.status === "done"
                  ? "border-emerald-400 bg-emerald-50"
                  : s.status === "active"
                    ? "border-brand bg-brand/10"
                    : s.status === "skipped"
                      ? "border-slate-200 bg-slate-50 opacity-50"
                      : "border-slate-200 bg-white"
              }`}>
                {s.status === "done" ? "✓" : s.status === "active" ? "…" : s.icon}
              </div>
              <div className="mt-1.5 text-[11px] font-medium text-slate-700">{s.label}</div>
              <div className="mt-0.5 line-clamp-2 px-1 text-[9.5px] leading-tight text-slate-500">
                {s.detail}
              </div>
            </div>

            {/* 展开的子项 */}
            {s.items.length > 0 && (s.status === "done" || s.status === "active") && (
              <div className="mt-2 space-y-1 rounded-lg bg-slate-50 p-2">
                {s.items.slice(0, 4).map((item, j) => (
                  <div key={j} className={`flex items-start gap-1 text-[9.5px] leading-tight ${
                    item.status === "warn" ? "text-amber-700" : "text-slate-600"
                  }`}>
                    <span className="mt-0.5">{item.status === "warn" ? "⚠" : item.status === "ok" ? "✓" : "·"}</span>
                    <span className="line-clamp-2">{item.label}</span>
                  </div>
                ))}
                {s.items.length > 4 && (
                  <div className="text-[9px] text-slate-400">+{s.items.length - 4} 更多</div>
                )}
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
