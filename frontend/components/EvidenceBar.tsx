"use client";

/**
 * 统一证据条：把一次分析里「可核验的数字」压成一行，/agent、/review、/fuse 共用。
 *
 * 设计约束（对应「结论敢被人查」）：
 *   - 每个数字都必须来自后端事件（citation_audit / plan_audit / guard_audit / done.summary），
 *     前端只做格式化，不做任何推算；拿不到就整条省略，绝不显示 0/0 或编一个数。
 *   - 缺数据的项直接不渲染（不是显示 0），避免「0 次拦截」和「没这项数据」被混为一谈。
 */

export type EvidenceTone = "ok" | "warn" | "muted";

export interface EvidenceItem {
  key: string;
  label: string;
  value: string;
  tone?: EvidenceTone;
  title?: string;
}

export interface EvidenceBarProps {
  /** 引用核验：回答里出现的条号中，本轮检索实际返回过的条数 */
  citation?: { verified: number; total: number } | null;
  /** 计划兑现：模型登记的计划步骤中，实际被工具覆盖的步数 */
  plan?: { covered: number; planned: number } | null;
  /** 事实闸拦截次数（计算参数与用户原话冲突被拦下的次数） */
  factBlocks?: number | null;
  /** 工具调用数与轮次 */
  tools?: { used: number; rounds?: number } | null;
  /** 本次耗时（毫秒），前端从请求开始计时 */
  durationMs?: number | null;
  /** 输出安全闸改写处数 */
  guardHits?: number | null;
  /** 多路径结论一致度；采样不足时传 null，不渲染这一项 */
  uncertainty?: { agreement: number; paths: number; decision?: string } | null;
  /** 降级标记：true 时显示降级说明（如「视觉通道降级」「检索降级」） */
  degraded?: boolean | null;
  degradedLabel?: string;
  /** 各页面特有的补充项（如融合的多源/冲突数），由调用方提供 */
  extra?: EvidenceItem[] | null;
  className?: string;
}

const TONE: Record<EvidenceTone, string> = {
  ok: "border-emerald-200 bg-emerald-50 text-emerald-800",
  warn: "border-amber-200 bg-amber-50 text-amber-800",
  muted: "border-slate-200 bg-slate-50 text-slate-600",
};

function fmtMs(ms: number): string {
  if (ms < 1000) return `${Math.round(ms)}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

export function EvidenceBar({
  citation,
  plan,
  factBlocks,
  tools,
  durationMs,
  guardHits,
  uncertainty,
  degraded,
  degradedLabel,
  extra,
  className = "",
}: EvidenceBarProps) {
  const items: EvidenceItem[] = [];

  if (citation && citation.total > 0) {
    const ok = citation.verified >= citation.total;
    items.push({
      key: "citation",
      label: "引用核验",
      value: `${citation.verified}/${citation.total}`,
      tone: ok ? "ok" : "warn",
      title: ok ? "回答里的条号全部是本轮检索实际返回过的" : "有未核验条号，正文已用 ⚠ 标注",
    });
  }

  if (plan && plan.planned > 0) {
    const ok = plan.covered >= plan.planned;
    items.push({
      key: "plan",
      label: "计划兑现",
      value: `${plan.covered}/${plan.planned}`,
      tone: ok ? "ok" : "warn",
      title: ok ? "登记的计划步骤都被工具覆盖" : "有计划步骤没有对应工具调用",
    });
  }

  if (typeof factBlocks === "number") {
    items.push({
      key: "fact",
      label: "事实闸拦截",
      value: `${factBlocks} 次`,
      tone: factBlocks > 0 ? "warn" : "muted",
      title: "计算参数与用户原话冲突时被确定性拦截的次数",
    });
  }

  if (tools) {
    const rounds = tools.rounds ? ` · ${tools.rounds} 轮` : "";
    items.push({
      key: "tools",
      label: "工具调用",
      value: `${tools.used} 个${rounds}`,
      tone: "muted",
    });
  }

  if (typeof durationMs === "number" && durationMs > 0) {
    items.push({ key: "duration", label: "耗时", value: fmtMs(durationMs), tone: "muted" });
  }

  if (typeof guardHits === "number") {
    items.push({
      key: "guard",
      label: "安全闸改写",
      value: `${guardHits} 处`,
      tone: guardHits > 0 ? "warn" : "muted",
      title: "绝对化承诺 / 越界意见 / 已废止法规 / 提示词泄露被改写的处数",
    });
  }

  // 一致度：只有真实采样结果才渲染（agreement 为 null / 路数不足时不显示）
  if (
    uncertainty &&
    uncertainty.paths > 1 &&
    typeof uncertainty.agreement === "number" &&
    Number.isFinite(uncertainty.agreement)
  ) {
    const pct = Math.round(Math.min(1, Math.max(0, uncertainty.agreement)) * 100);
    const warn = uncertainty.decision === "caution" || uncertainty.decision === "refuse";
    items.push({
      key: "consistency",
      label: "结论一致度",
      value: `${pct}% · ${uncertainty.paths}路`,
      tone: warn ? "warn" : "ok",
      title:
        uncertainty.decision === "refuse"
          ? "多路采样的结论分歧过大，本次未给出确定结论"
          : warn
            ? "多路采样的结论要点分歧较大，正文已标注建议线下核实"
            : "多路独立采样的结论要点基本一致",
    });
  }

  if (degraded) {
    items.push({
      key: "degraded",
      label: "降级",
      value: degradedLabel || "部分来源降级",
      tone: "warn",
    });
  }

  for (const e of extra || []) items.push(e);

  if (items.length === 0) return null;

  return (
    <div
      data-testid="evidence-bar"
      className={`flex flex-wrap items-center gap-1.5 ${className}`}
    >
      {items.map((it) => (
        <span
          key={it.key}
          data-testid={`evidence-${it.key}`}
          title={it.title}
          className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] leading-5 ${
            TONE[it.tone ?? "muted"]
          }`}
        >
          <span className="opacity-70">{it.label}</span>
          <span className="font-medium">{it.value}</span>
        </span>
      ))}
    </div>
  );
}
