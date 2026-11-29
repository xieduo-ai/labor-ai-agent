import type { ReactNode } from "react";

export type Tone = "green" | "yellow" | "gray" | "red" | "amber" | "blue";

const TONE_CLASS: Record<Tone, string> = {
  green: "border-emerald-400/25 bg-emerald-400/10 text-emerald-300",
  yellow: "border-yellow-400/25 bg-yellow-400/10 text-yellow-300",
  amber: "border-amber-400/25 bg-amber-400/10 text-amber-300",
  red: "border-red-400/25 bg-red-400/10 text-red-300",
  gray: "border-white/10 bg-white/5 text-white/55",
  blue: "border-sky-400/25 bg-sky-400/10 text-sky-300",
};

export function Badge({ children, tone = "gray" }: { children: ReactNode; tone?: Tone }) {
  return (
    <span
      className={`inline-flex shrink-0 items-center rounded border px-2 py-0.5 text-[11px] leading-4 ${TONE_CLASS[tone]}`}
    >
      {children}
    </span>
  );
}

export function Card({
  title,
  extra,
  children,
}: {
  title: string;
  extra?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="rounded-2xl border border-white/10 bg-white/5 p-5">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-[13px] font-medium tracking-wide text-white/80">{title}</h2>
        {extra}
      </div>
      {children}
    </section>
  );
}

export function money(n: number | null | undefined): string {
  return n == null || Number.isNaN(n) ? "—" : `¥ ${n.toLocaleString()}`;
}

type Meta = { label: string; tone: Tone };

export const ISSUE_STATUS: Record<string, Meta> = {
  supported: { label: "要件基本满足", tone: "green" },
  partial: { label: "部分满足", tone: "yellow" },
  candidate: { label: "待核对", tone: "gray" },
  unsupported: { label: "要件不足", tone: "red" },
  excluded: { label: "不适用", tone: "gray" },
};

export const RISK: Record<string, { label: string; tone: Tone; bar: string }> = {
  高: { label: "高风险", tone: "red", bar: "bg-red-400" },
  中: { label: "中风险", tone: "yellow", bar: "bg-yellow-400" },
  低: { label: "低风险", tone: "green", bar: "bg-emerald-400" },
  无: { label: "无风险", tone: "gray", bar: "bg-white/30" },
};

export const ELEMENT_STATUS: Record<string, Meta> = {
  satisfied: { label: "已满足", tone: "green" },
  missing: { label: "缺失", tone: "red" },
  disputed: { label: "有争议", tone: "yellow" },
  unknown: { label: "待核实", tone: "gray" },
  not_required: { label: "非必需", tone: "gray" },
};

export const BURDEN: Record<string, string> = {
  claimant: "己方举证",
  employer: "用人单位举证",
  shared: "共同举证",
};

export const DEADLINE_STATUS: Record<string, Meta> = {
  pending: { label: "未到期", tone: "gray" },
  urgent: { label: "紧急", tone: "amber" },
  expired: { label: "已过期", tone: "red" },
  met: { label: "已完成", tone: "green" },
  unknown: { label: "待确认", tone: "gray" },
  not_applicable: { label: "不适用", tone: "gray" },
};

export const EVIDENCE_STATUS: Record<string, Meta> = {
  possessed: { label: "已持有", tone: "green" },
  missing: { label: "缺失", tone: "red" },
  disputed: { label: "有争议", tone: "yellow" },
  not_needed: { label: "不需要", tone: "gray" },
};

export const CASE_STATUS: Record<string, string> = {
  draft: "草稿",
  analyzed: "已分析",
  documented: "已出文书",
  archived: "已归档",
};

export const DOC_TYPE_LABEL: Record<string, string> = {
  arbitration_application: "仲裁申请书",
  evidence_list: "证据清单",
  forced_resignation_notice: "被迫解除通知书",
  demand_letter: "催告函",
  labor_inspection_complaint: "劳动监察投诉书",
  review_report: "审查报告",
  contract_redline: "合同修订稿",
  policy_remediation: "制度整改建议",
};

export function metaOf(map: Record<string, Meta>, key: string): Meta {
  return map[key] ?? { label: key || "未知", tone: "gray" };
}
