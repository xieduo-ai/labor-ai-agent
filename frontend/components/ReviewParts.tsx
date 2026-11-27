"use client";

import { memo, useMemo, useState } from "react";
import type {
  ClauseRef,
  ContractFacts,
  ReviewItem,
  ReviewSummary,
  RevisionItem,
} from "@/lib/api";

export const LEVEL_STYLE: Record<string, string> = {
  高: "bg-red-50 border-red-200 text-red-700",
  中: "bg-amber-50 border-amber-200 text-amber-700",
  低: "bg-yellow-50 border-yellow-200 text-yellow-700",
  无: "bg-green-50 border-green-200 text-green-700",
  未知: "bg-slate-50 border-slate-200 text-slate-600",
};

export const LEVEL_DOT: Record<string, string> = {
  高: "🔴",
  中: "🟠",
  低: "🟡",
  无: "🟢",
  未知: "⚪",
};

/** 后端零引用时返回 null，必须显示「—」而不是伪造 100% */
export function rate(v: number | null): string {
  return v == null ? "—" : `${(v * 100).toFixed(1)}%`;
}

export const Stat = memo(function Stat({
  label,
  value,
  danger,
  warn,
}: {
  label: string;
  value: number;
  danger?: boolean;
  warn?: boolean;
}) {
  return (
    <div className="rounded-xl bg-white p-3 text-center shadow-sm">
      <div
        className={`text-2xl font-bold ${
          danger ? "text-red-600" : warn ? "text-amber-600" : "text-slate-900"
        }`}
      >
        {value}
      </div>
      <div className="mt-1 text-xs text-slate-500">{label}</div>
    </div>
  );
});

/**
 * 风险卡。流式审查每到达一条就往数组里追加一条，如果卡片不是 memo，
 * 每次 setState 都会让前面所有卡片跟着重渲染 —— 用 memo 把渲染开销限制在新增的一张。
 */
export const RiskCard = memo(function RiskCard({ item }: { item: ReviewItem }) {
  return (
    <div className={`rounded-xl border p-4 ${LEVEL_STYLE[item.risk_level] || LEVEL_STYLE["未知"]}`}>
      <div className="font-medium">
        {LEVEL_DOT[item.risk_level]} {item.risk_type} · {item.clause_label}
      </div>
      <div className="mt-2 text-sm">
        <strong>问题：</strong>
        {item.issue}
      </div>
      {item.suggestion && (
        <div className="mt-1 text-sm">
          <strong>建议：</strong>
          {item.suggestion}
        </div>
      )}
      {/* 「如果签了会怎样」：把法律风险翻译成生活语言，是老师重点要求的一栏 */}
      {item.consequence && item.consequence !== "—" && (
        <div className="mt-2 rounded-lg bg-rose-50 px-3 py-2 text-[13px] leading-relaxed text-rose-800">
          <span className="font-medium">如果签了会怎样：</span>
          {item.consequence}
        </div>
      )}
      {item.legal_basis.length > 0 && (
        <div className="mt-2 border-t border-current/10 pt-2 text-xs">
          {item.legal_basis.map((b, i) => (
            <div key={i} className="mt-1">
              《{b.law}》{b.article}{" "}
              {b.law.includes("解释（二）") && (
                <span className="mr-1 rounded bg-brand/10 px-1 py-0.5 text-[10px] font-medium text-brand">
                  2025 新规
                </span>
              )}
              {b.exists ? (b.quote_ok ? "✅ 原文核对一致" : "⚠️ 摘录与原文不符") : "⚠️ 依据存疑"}
              {b.quote && <span className="ml-1 opacity-70">— {b.quote}</span>}
            </div>
          ))}
        </div>
      )}
      {item.insufficient_basis && (
        <div className="mt-2 text-xs leading-relaxed">
          ⚠️ 这类约定在司法实践中普遍被认定有问题，但各地裁判口径可能有差异；
          建议就当地标准再咨询人社部门或仲裁机构。
        </div>
      )}
    </div>
  );
});

/** 汇总区：统计卡 + 失败提示 + 引用可信度。手机端两列，桌面四列。 */
export function ReviewStats({
  summary,
  cleanCount,
}: {
  summary: ReviewSummary;
  cleanCount: number;
}) {
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat label="条款" value={summary.clauses} />
        <Stat label="🔴 高风险" value={summary.high} danger />
        <Stat label="🟠 中风险" value={summary.mid} warn />
        <Stat label="🟡 低风险" value={summary.low} />
      </div>
      {/* 有条款失败时先亮出「结果不完整」，避免 0 风险被误读成「合同没问题」 */}
      {summary.failed > 0 && (
        <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-xs leading-relaxed text-red-700">
          ⚠️ 有 {summary.failed} 条审查失败，本次结果<strong>不完整</strong>，下面的风险统计仅覆盖成功的{" "}
          {summary.clauses - summary.failed} 条，不能作为「合同无风险」的结论。
        </div>
      )}
      {/* 引用可信度：closed-set 校验是本项目的核心卖点，直接亮出来 */}
      <div className="rounded-xl bg-slate-50 p-3 text-xs leading-relaxed text-slate-500">
        引用有效率 {rate(summary.citation_valid_rate)} · 摘录逐字率{" "}
        {rate(summary.quote_match_rate)} · 另有 {cleanCount} 条条款未发现明显风险
        {summary.insufficient_basis > 0 &&
          ` · ${summary.insufficient_basis} 条已标注「依据不足」`}
      </div>
    </div>
  );
}

/**
 * 新规适用横幅：本次审查有条款引用了 2025-09-01 施行的司法解释（二）时露出。
 * 评委/用户能一眼看到「系统用的是最新裁判口径」，而不是只藏在风险卡的小字里。
 */
export function NewRuleBanner({ items }: { items: ReviewItem[] }) {
  const articles = useMemo(() => {
    const seen = new Set<string>();
    const out: string[] = [];
    for (const it of items) {
      for (const b of it.legal_basis) {
        if (b.law.includes("解释（二）") && !seen.has(b.article)) {
          seen.add(b.article);
          out.push(b.article);
        }
      }
    }
    return out;
  }, [items]);

  if (articles.length === 0) return null;
  return (
    <div className="mt-4 rounded-xl border border-brand/30 bg-brand/5 p-3 text-xs leading-relaxed text-slate-700">
      <span className="font-medium text-brand">📌 本次已适用 2025 新规</span>
      <span className="ml-1">
        《劳动争议司法解释（二）》（2025-09-01 施行）{articles.join("、")}
      </span>
      <div className="mt-1 text-slate-500">
        新规条文已并入对应风险卡的「法律依据」，可在风险卡中逐条核对原文。
      </div>
    </div>
  );
}

const CHECK_STYLE: Record<string, string> = {
  高: "border-red-200 bg-red-50 text-red-700",
  中: "border-amber-200 bg-amber-50 text-amber-700",
  低: "border-yellow-200 bg-yellow-50 text-yellow-700",
  通过: "border-emerald-200 bg-emerald-50 text-emerald-700",
};const CHECK_DOT: Record<string, string> = {
  高: "🔴",
  中: "🟠",
  低: "🟡",
  通过: "✅",
};

/**
 * 合同要素核对卡。
 * 规则字段（期限/工资/试用期）由代码计算，模型字段必须带原文摘录，
 * 逐字命中才显示 ✅ —— 找不到就写「未识别」，不猜。
 */
export function FactsCard({ facts }: { facts: ContractFacts }) {
  const s = facts.summary;
  return (
    <div className="mt-4 rounded-2xl bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-semibold text-slate-800">🧾 合同要素核对</h2>
        <span className="text-[11px] text-slate-400">
          已识别 {s.found}/{s.total} 项 · 原文核对 {s.verified} 项
        </span>
        {s.high > 0 && <span className="text-[11px] text-red-600">🔴 {s.high}</span>}
        {s.mid > 0 && <span className="text-[11px] text-amber-600">🟠 {s.mid}</span>}
        {s.low > 0 && <span className="text-[11px] text-yellow-600">🟡 {s.low}</span>}
      </div>

      {facts.note && (
        <div className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-2 py-1.5 text-[11px] leading-relaxed text-amber-700">
          ⚠️ {facts.note}
        </div>
      )}

      <dl className="mt-3 grid gap-2 sm:grid-cols-2">
        {facts.fields.map((f) => (
          <div key={f.key} className="rounded-lg bg-slate-50 px-2.5 py-2">
            <dt className="flex items-center gap-1 text-[11px] text-slate-400">
              {f.label}
              {f.source === "rule" && f.value && (
                <span className="rounded bg-brand/10 px-1 text-[10px] text-brand">规则计算</span>
              )}
            </dt>
            <dd className={`mt-0.5 text-sm ${f.value ? "text-slate-800" : "text-slate-400"}`}>
              {f.value || "未识别"}
            </dd>
            {f.quote && (
              <div className="mt-1 line-clamp-2 text-[11px] leading-relaxed text-slate-500">
                原文：{f.quote}
                <span className={f.verified ? "text-emerald-600" : "text-amber-600"}>
                  {f.verified ? " ✅ 逐字核对" : " ⚠️ 未逐字匹配"}
                </span>
              </div>
            )}
          </div>
        ))}
      </dl>

      {facts.checks.length > 0 && (
        <ul className="mt-3 space-y-1.5">
          {facts.checks.map((c, i) => (
            <li
              key={i}
              className={`rounded-lg border px-2.5 py-2 text-xs leading-relaxed ${
                CHECK_STYLE[c.level] || CHECK_STYLE["通过"]
              }`}
            >
              <div className="font-medium">
                {CHECK_DOT[c.level] || "•"} {c.title}
                {c.rule !== "—" && <span className="ml-1 font-normal opacity-60">· {c.rule}</span>}
              </div>
              <div className="mt-0.5 opacity-90">{c.detail}</div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const RISK_RANK: Record<string, number> = { 高: 0, 中: 1, 低: 2, 未知: 3, 无: 4 };

/**
 * 双栏审查工作台：左栏是合同原文条款索引（锚点），右栏是当前条款的问题与修订稿。
 * 流式过程中左侧随着 meta 的 clause_index 一次铺全，审查结果按 seq 回填；
 * 未点击时自动跟随最新一条有风险的条款，点击后固定用户选择。
 */
export function ReviewBoard({
  clauseIndex,
  items,
  revisions,
  failed,
  loading,
}: {
  clauseIndex: ClauseRef[];
  items: ReviewItem[];
  revisions: RevisionItem[];
  /** 审查失败的条款序号 */
  failed: number[];
  loading: boolean;
}) {
  const failedSet = useMemo(() => new Set(failed), [failed]);
  const revisionMap = useMemo(
    () => new Map(revisions.map((r) => [r.seq, r])),
    [revisions]
  );

  const groups = useMemo(() => {
    const bySeq = new Map<number, ReviewItem[]>();
    for (const it of items) {
      const seq = it.seq ?? 0;
      const list = bySeq.get(seq) ?? [];
      list.push(it);
      bySeq.set(seq, list);
    }
    return clauseIndex.map((c) => {
      const its = bySeq.get(c.seq) ?? [];
      const level = its.reduce(
        (best, it) => (RISK_RANK[it.risk_level] < RISK_RANK[best] ? it.risk_level : best),
        "无"
      );
      return { ...c, items: its, level, failed: failedSet.has(c.seq) };
    });
  }, [clauseIndex, items, failedSet]);

  // 默认跟随最后一条有风险的条款；用户点击后固定选择
  const defaultActive = useMemo(() => {
    for (let i = groups.length - 1; i >= 0; i--) {
      if (groups[i].level !== "无" && !groups[i].failed) return i;
    }
    return 0;
  }, [groups]);

  const [choice, setChoice] = useState<number | null>(null);
  if (groups.length === 0) return null;
  const active = Math.min(choice ?? defaultActive, groups.length - 1);
  const g = groups[active];
  const rev = revisionMap.get(g.seq);
  const riskItems = g.items.filter((it) => it.risk_level !== "无");
  const clean = g.items.filter((it) => it.risk_level === "无");

  return (
    <div className="mt-4 grid gap-4 lg:grid-cols-2">
      <section className="overflow-hidden rounded-2xl bg-white shadow-sm">
        <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
          <h2 className="text-sm font-semibold text-slate-800">📑 原文条款</h2>
          <span className="text-[11px] text-slate-400">点击条款查看问题</span>
        </div>
        <ol className="max-h-[620px] divide-y divide-slate-100 overflow-auto">
          {groups.map((item, i) => (
            <li key={item.seq}>
              <button
                type="button"
                onClick={() => setChoice(i)}
                className={`w-full px-4 py-3 text-left transition ${
                  i === active
                    ? "bg-brand/5 ring-1 ring-inset ring-brand/30"
                    : "hover:bg-slate-50"
                }`}
              >
                <div className="flex items-center gap-2">
                  <span>{LEVEL_DOT[item.level] || "⚪"}</span>
                  <span className="text-xs font-semibold text-slate-700">{item.label}</span>
                  {item.failed && (
                    <span className="text-[11px] text-amber-600">审查失败</span>
                  )}
                  {item.level !== "无" && item.items.length > 0 && (
                    <span
                      className={`ml-auto rounded-full border px-2 py-0.5 text-[10px] ${
                        LEVEL_STYLE[item.level] || LEVEL_STYLE["未知"]
                      }`}
                    >
                      {riskItemsCount(item.items)} 个问题
                    </span>
                  )}
                </div>
                <p className="mt-1 line-clamp-3 text-xs leading-relaxed text-slate-500">
                  {item.text.replace(/\s+/g, " ").trim()}
                </p>
              </button>
            </li>
          ))}
        </ol>
      </section>

      <section className="overflow-hidden rounded-2xl bg-white shadow-sm">
        <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
          <h2 className="text-sm font-semibold text-slate-800">
            {LEVEL_DOT[g.level] || "⚪"} {g.label} · 问题与修订
          </h2>
          <span className="text-[11px] text-slate-400">
            {g.items.length > 0 ? `${riskItems.length} 个问题` : ""}
          </span>
        </div>
        <div className="max-h-[620px] space-y-3 overflow-auto p-4">
          <details className="rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">
            <summary className="cursor-pointer select-none">查看本条款原文</summary>
            <p className="mt-1 whitespace-pre-wrap leading-relaxed">{g.text}</p>
          </details>

          {g.failed ? (
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-relaxed text-amber-700">
              ⚠️ 本条审查失败，未得出可靠结论。可稍后重试，或把该条款拆成更短的一段再审查。
            </div>
          ) : g.items.length === 0 ? (
            <div className="flex items-center gap-2 rounded-xl border border-dashed border-slate-200 p-4 text-xs text-slate-400">
              {loading && (
                <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-brand border-t-transparent" />
              )}
              {loading ? "正在审查本条…" : "本条未返回审查结果"}
            </div>
          ) : riskItems.length === 0 ? (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50/60 p-3 text-xs leading-relaxed text-emerald-800">
              ✅ 已核对，未发现明显风险。
              {clean.length > 0 && (
                <span className="block mt-1 opacity-70">
                  {clean.map((it) => it.issue).join("；")}
                </span>
              )}
            </div>
          ) : (
            riskItems.map((it, i) => <RiskCard key={i} item={it} />)
          )}

          {rev && (
            <div className="rounded-xl border border-brand/30 bg-brand/5 p-3">
              <div className="flex flex-wrap items-center gap-2 text-xs font-medium text-brand">
                ✍️ 修订建议
                <span className="font-normal text-slate-400">AI 生成，签约前需人工确认</span>
                {rev.status === "manual" && (
                  <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] text-amber-700">
                    需人工修改
                  </span>
                )}
              </div>
              {rev.revised && (
                <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-slate-800">
                  {rev.revised}
                </p>
              )}
              {rev.changes.length > 0 && (
                <ul className="mt-2 list-disc space-y-1 pl-4 text-xs leading-relaxed text-slate-600">
                  {rev.changes.map((c, i) => (
                    <li key={i}>{c}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      </section>
    </div>
  );
}

function riskItemsCount(items: ReviewItem[]): number {
  return items.filter((it) => it.risk_level !== "无").length;
}
