import type { ReactNode } from "react";
import type { CitationAudit, FactAudit, PlanAudit } from "@/lib/api";

export interface AuditToolStep {
  tool: string;
  status: "running" | "done";
  result?: Record<string, unknown>;
}

interface FactConflict {
  slot: string;
  label: string;
  provided: unknown;
  expected?: unknown;
  expected_display?: string;
}

interface MissingFact {
  slot: string;
  label: string;
  provided?: unknown;
  reason: string;
}

type Tone = "green" | "amber" | "slate";

const TONES: Record<Tone, string> = {
  green: "border-emerald-200 bg-emerald-50/70 text-emerald-800",
  amber: "border-amber-200 bg-amber-50/80 text-amber-800",
  slate: "border-slate-200 bg-slate-50 text-slate-600",
};

function AuditNode({
  index,
  title,
  status,
  tone,
  children,
}: {
  index: number;
  title: string;
  status: string;
  tone: Tone;
  children: ReactNode;
}) {
  return (
    <div className={`rounded-xl border p-3 ${TONES[tone]}`}>
      <div className="flex items-center gap-2">
        <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-white/80 text-[10px] font-semibold">
          {index}
        </span>
        <span className="text-[12px] font-semibold">{title}</span>
      </div>
      <div className="mt-2 text-[12px] font-medium">{status}</div>
      <div className="mt-1 text-[10.5px] leading-relaxed opacity-80">{children}</div>
    </div>
  );
}

/** 单次计算被事实闸门拦截时，公开冲突值与缺失原因，不展示伪造的 0 元结果。 */
export function FactBlockDetail({ result }: { result: Record<string, unknown> }) {
  if (result.fact_check !== "blocked") return null;
  const conflicts = Array.isArray(result.fact_conflicts)
    ? (result.fact_conflicts as FactConflict[])
    : [];
  const missing = Array.isArray(result.missing_facts)
    ? (result.missing_facts as MissingFact[])
    : [];

  return (
    <div className="mt-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-[11px] leading-relaxed text-amber-900">
      <div className="font-medium">计算未执行：工具参数未通过事实核验</div>
      {conflicts.length > 0 && (
        <ul className="mt-2 space-y-1">
          {conflicts.map((c, i) => (
            <li key={`${c.slot}-${i}`}>
              {c.label}：工具填入 {String(c.provided)}，用户已确认
              <span className="font-medium"> {c.expected_display ?? String(c.expected ?? "")}</span>
            </li>
          ))}
        </ul>
      )}
      {missing.length > 0 && (
        <ul className="mt-2 space-y-1">
          {missing.map((m, i) => (
            <li key={`${m.slot}-${i}`}>
              {m.label}：{m.reason}
              {m.provided !== undefined ? `（工具填入 ${String(m.provided)}）` : ""}
            </li>
          ))}
        </ul>
      )}
      <div className="mt-2 text-[10.5px] text-amber-700">
        系统不会静默改数；模型只能按用户原话修正参数，或明确追问缺失事实。
      </div>
    </div>
  );
}

/** 把事实、计划、工具和引用四道核验放在同一视图，详细过程仍由下方时间线承载。 */
export function AgentAuditPanel({
  factAudit,
  planAudit,
  citationAudit,
  steps,
  factBlocks,
}: {
  factAudit: FactAudit | null;
  planAudit: PlanAudit | null;
  citationAudit: CitationAudit | null;
  steps: AuditToolStep[];
  factBlocks: number;
}) {
  const slots = factAudit ? Object.entries(factAudit.slots) : [];
  const blockedSteps = steps.filter((s) => s.result?.fact_check === "blocked");
  const blockedCount = Math.max(factBlocks, blockedSteps.length);
  const successCount = steps.filter((s) => s.status === "done" && !s.result?.error).length;
  const failedCount = steps.filter((s) => s.status === "done" && Boolean(s.result?.error)).length;
  const calcRecovered = steps.some(
    (s) => s.tool === "calc_compensation" && s.status === "done" && !s.result?.error
  );

  const factTone: Tone = factAudit?.missing.length
    ? "amber"
    : factAudit && (factAudit.known.length > 0 || factAudit.required.length > 0)
      ? "green"
      : "slate";
  const planTone: Tone = planAudit && !planAudit.complete ? "amber" : planAudit ? "green" : "slate";
  const toolTone: Tone = failedCount && !calcRecovered ? "amber" : steps.length ? "green" : "slate";
  const citationTone: Tone = citationAudit?.unverified.length
    ? "amber"
    : citationAudit
      ? "green"
      : "slate";

  return (
    <section aria-label="Agent 四道核验" className="rounded-xl border border-slate-200 bg-white p-3">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <span className="text-[12px] font-semibold text-slate-800">四道核验</span>
        <span className="text-[10px] text-slate-400">事实 → 计划 → 工具 → 引用</span>
        <span className="ml-auto text-[10px] text-slate-400">仅展示本次实际记录</span>
      </div>

      <div className="grid grid-cols-2 gap-2 xl:grid-cols-4">
        <AuditNode
          index={1}
          title="事实槽位"
          tone={factTone}
          status={
            !factAudit
              ? "等待事实抽取"
              : factAudit.missing.length
                ? `待补 ${factAudit.missing.length} 项`
                : factAudit.required.length
                  ? "必要事实齐全"
                  : factAudit.known.length
                    ? "已记录明确事实"
                    : "无数值计算槽位"
          }
        >
          {factAudit
            ? factAudit.known.length || factAudit.required.length
              ? `${factAudit.known.length} 项事实 · ${factAudit.turns} 轮用户陈述${
                  factAudit.carried_from_history.length
                    ? ` · 继承 ${factAudit.carried_from_history.length} 项`
                    : ""
                }`
              : "本问题无需数值计算事实"
            : "只采信用户原话"}
        </AuditNode>

        <AuditNode
          index={2}
          title="计划执行"
          tone={planTone}
          status={
            !planAudit
              ? "等待计划核对"
              : planAudit.planned
                ? `${planAudit.covered}/${planAudit.planned} 步已覆盖`
                : "无需多步计划"
          }
        >
          {planAudit?.missing_tools.length
            ? `缺少工具：${planAudit.missing_tools.join("、")}`
            : "承诺步骤与实际成功调用比对"}
        </AuditNode>

        <AuditNode
          index={3}
          title="工具结果"
          tone={toolTone}
          status={steps.length ? `${successCount} 成功 · ${failedCount} 未执行` : "未调用工具"}
        >
          {blockedCount
            ? `事实闸门拦截 ${blockedCount} 次${calcRecovered ? "，后续已成功计算" : ""}`
            : "计算器、检索等返回真实结果"}
        </AuditNode>

        <AuditNode
          index={4}
          title="引用核验"
          tone={citationTone}
          status={
            !citationAudit
              ? "等待生成回答"
              : citationAudit.total
                ? `${citationAudit.verified}/${citationAudit.total} 处命中`
                : "未引用具体条号"
          }
        >
          {citationAudit?.unverified.length
            ? `未核验：${citationAudit.unverified.join("、")}`
            : "回答条号与本次检索白名单比对"}
        </AuditNode>
      </div>

      {factAudit && (
        <div className="mt-3 border-t border-slate-100 pt-3">
          {factAudit.claim_labels.length > 0 && (
            <div className="mb-2 flex flex-wrap items-center gap-1.5 text-[10.5px] text-slate-500">
              <span>当前争议</span>
              {factAudit.claim_labels.map((label) => (
                <span key={label} className="rounded bg-blue-50 px-1.5 py-0.5 text-blue-700">
                  {label}
                </span>
              ))}
            </div>
          )}

          {slots.length > 0 && (
            <div className="grid gap-2 sm:grid-cols-2">
              {slots.map(([key, slot]) => (
                <div key={key} className="rounded-lg bg-slate-50 px-2.5 py-2">
                  <div className="flex items-center gap-1.5 text-[10.5px] text-slate-500">
                    <span>{slot.label}</span>
                    <span className={`ml-auto rounded px-1.5 py-0.5 ${
                      slot.origin === "history"
                        ? "bg-indigo-50 text-indigo-600"
                        : "bg-emerald-50 text-emerald-700"
                    }`}>
                      {slot.origin === "history" ? `历史第 ${slot.turn} 轮` : "本轮"}
                    </span>
                  </div>
                  <div className="mt-1 text-[12px] font-medium text-slate-800">{slot.display}</div>
                  <div className="mt-0.5 text-[10px] text-slate-400">原话：“{slot.evidence}”</div>
                </div>
              ))}
            </div>
          )}

          {factAudit.missing_labels.length > 0 && (
            <div className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-2 text-[11px] text-amber-800">
              精确计算还需补充：{factAudit.missing_labels.join("、")}。系统不会用默认值代替。
            </div>
          )}
          <div className="mt-2 text-[10px] leading-relaxed text-slate-400">
            后轮可纠正前轮数值；助手历史回答不参与事实抽取，审计日志不记录事实值或原话。
          </div>
        </div>
      )}

      {blockedSteps.map((step, i) => (
        <FactBlockDetail key={`${step.tool}-${i}`} result={step.result ?? {}} />
      ))}
    </section>
  );
}
