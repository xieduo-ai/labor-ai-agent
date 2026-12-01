"use client";

import { FactBlockDetail } from "@/components/AgentAuditPanel";
import { RelationResult } from "@/components/RelationResult";

/** 一次工具调用 + 它的结果，合成时间线上的一张卡 */
export interface ToolStep {
  tool: string;
  label: string;
  args?: Record<string, unknown>;
  detail?: string;
  result?: Record<string, unknown>;
  status: "running" | "done";
}

/** 把工具入参渲染成人话，让用户看得懂 Agent 拿什么去调了工具 */
export function argsText(tool: string, args?: Record<string, unknown>): string {
  if (!args) return "";
  if (tool === "search_law") return `检索「${args.query}」`;
  if (tool === "calc_compensation") {
    const map: Record<string, string> = {
      illegal: "违法解除",
      normal: "协商/裁员",
      no_fault: "未提前30天通知",
      expire: "合同到期不续签",
    };
    const s = map[String(args.scenario)] ?? String(args.scenario ?? "");
    return `月薪 ${args.monthly_wage} 元 · 工龄 ${args.work_years} 年 · ${s}`;
  }
  if (tool === "review_contract") return `合同 ${String(args.contract_text ?? "").length} 字`;
  if (tool === "assess_employment_relation") return "仅使用全部用户轮次原话，不采信模型补述";
  if (tool === "draft_arbitration_letter") return "按当事人陈述起草";
  return Object.entries(args).map(([k, v]) => `${k}=${String(v)}`).join(" · ");
}

/** 工具返回值的可视化：法条原文、金额公式、文书草稿都要能看见 */
export function ResultDetail({ step }: { step: ToolStep }) {
  const r = step.result;
  if (!r) return null;

  if (step.tool === "search_law") {
    const arts = (r.articles as Array<{ law: string; article: string; text: string }>) ?? [];
    return (
      <div className="mt-2 space-y-2">
        {arts.map((a, i) => (
          <div key={i} className="rounded-lg bg-slate-50 p-2.5">
            <div className="text-xs font-medium text-slate-700">《{a.law}》{a.article}</div>
            <div className="mt-1 line-clamp-3 text-[11px] leading-relaxed text-slate-500">{a.text}</div>
          </div>
        ))}
      </div>
    );
  }
  if (step.tool === "assess_employment_relation") {
    return <RelationResult result={r} />;
  }
  if (step.tool === "calc_compensation") {
    if (r.fact_check === "blocked") return <FactBlockDetail result={r} />;
    return (
      <div className="mt-2 rounded-lg bg-slate-50 p-3">
        <div className="text-lg font-bold text-slate-900">¥ {Number(r.amount ?? 0).toLocaleString()}</div>
        <div className="mt-1 font-mono text-xs text-slate-600">{String(r.formula ?? "")}</div>
        <div className="mt-1 text-[11px] text-slate-500">{String(r.note ?? "")}</div>
      </div>
    );
  }
  if (step.tool === "review_contract") {
    const high = (r.high_risk as Array<{ clause_label: string; issue: string }>) ?? [];
    if (!high.length) return <div className="mt-2 text-xs text-slate-500">未发现高风险条款</div>;
    return (
      <div className="mt-2 space-y-1.5">
        {high.map((h, i) => (
          <div key={i} className="rounded-lg bg-red-50 p-2 text-xs text-red-800">
            {h.clause_label}：{h.issue}
          </div>
        ))}
      </div>
    );
  }
  if (step.tool === "draft_arbitration_letter") {
    return (
      <pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap rounded-lg bg-slate-50 p-3 text-[11px] leading-relaxed text-slate-700">
        {String(r.document ?? "")}
      </pre>
    );
  }
  return null;
}
