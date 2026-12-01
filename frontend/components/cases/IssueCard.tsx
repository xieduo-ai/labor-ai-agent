"use client";

import type { CaseAmount, CaseIssue } from "@/lib/cases";
import {
  Badge,
  BURDEN,
  ELEMENT_STATUS,
  EVIDENCE_STATUS,
  ISSUE_STATUS,
  RISK,
  metaOf,
  money,
} from "./shared";

/**
 * 单个争议焦点：折叠态只给结论、风险、要件进度与关联金额；
 * 展开后才是可核验的要件 / 证据 / 法条，避免首屏堆满表格。
 */
export function IssueCard({ issue, amounts }: { issue: CaseIssue; amounts: CaseAmount[] }) {
  const required = issue.elements.filter((e) => e.required);
  const satisfied = required.filter((e) => e.status === "satisfied").length;
  const status = metaOf(ISSUE_STATUS, issue.status);
  const risk = RISK[issue.risk_level] ?? RISK["无"];
  const linked = issue.amount_ids
    .map((id) => amounts.find((a) => a.amount_id === id))
    .filter((a): a is CaseAmount => Boolean(a));

  return (
    <details className="group rounded-xl border border-white/10 bg-white/[0.03]">
      <summary className="cursor-pointer list-none px-4 py-3 [&::-webkit-details-marker]:hidden">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13.5px] font-medium text-white/90">{issue.label}</span>
          <Badge tone={status.tone}>{status.label}</Badge>
          <Badge tone={risk.tone}>{risk.label}</Badge>
          <span className="text-[11px] text-white/45">
            要件 {satisfied}/{required.length}
          </span>
          <span className="ml-auto text-[11px] text-white/35 group-open:hidden">展开</span>
          <span className="ml-auto hidden text-[11px] text-white/35 group-open:inline">收起</span>
        </div>

        {issue.summary && (
          <p className="mt-2 text-[12.5px] leading-relaxed text-white/60">{issue.summary}</p>
        )}

        {linked.length > 0 && (
          <div className="mt-2 space-y-1">
            {linked.map((a) => (
              <div key={a.amount_id} className="flex flex-wrap items-baseline gap-2 text-[12px] text-white/70">
                <span className="text-white/55">{a.label}</span>
                {a.result === 0 ? (
                  <Badge tone="gray">不适用 · 无经济补偿</Badge>
                ) : (
                  <>
                    <span className="font-medium text-amber-300">{money(a.result)}</span>
                    <span className="font-mono text-[10.5px] text-white/40">{a.formula}</span>
                  </>
                )}
              </div>
            ))}
          </div>
        )}

        {issue.missing_facts.length > 0 && (
          <div className="mt-2 text-[11px] leading-relaxed text-amber-300/80">
            待补充：{issue.missing_facts.join("、")}
          </div>
        )}
      </summary>

      <div className="space-y-4 border-t border-white/10 px-4 pb-4 pt-3">
        {issue.elements.length > 0 && (
          <div>
            <div className="mb-1.5 text-[11px] font-medium tracking-wide text-white/45">构成要件</div>
            <div className="space-y-1.5">
              {issue.elements.map((e) => {
                const el = metaOf(ELEMENT_STATUS, e.status);
                return (
                  <div key={e.key} className="rounded-lg bg-white/[0.03] px-3 py-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-[12px] text-white/80">{e.label}</span>
                      {e.required && <span className="text-[10px] text-white/30">必需</span>}
                      <Badge tone={el.tone}>{el.label}</Badge>
                      <span className="text-[10.5px] text-white/40">
                        {BURDEN[e.burden] ?? e.burden}
                      </span>
                    </div>
                    {e.finding && (
                      <div className="mt-1 text-[11.5px] leading-relaxed text-white/55">{e.finding}</div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {issue.evidence.length > 0 && (
          <div>
            <div className="mb-1.5 text-[11px] font-medium tracking-wide text-white/45">证据</div>
            <div className="flex flex-wrap gap-1.5">
              {issue.evidence.map((ev) => {
                const st = metaOf(EVIDENCE_STATUS, ev.status);
                return (
                  <span
                    key={ev.key}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-white/[0.03] px-2.5 py-1"
                  >
                    <span className="text-[11.5px] text-white/70">{ev.label}</span>
                    <Badge tone={st.tone}>{st.label}</Badge>
                  </span>
                );
              })}
            </div>
          </div>
        )}

        {issue.articles.length > 0 && (
          <div>
            <div className="mb-1.5 text-[11px] font-medium tracking-wide text-white/45">法律依据</div>
            <div className="space-y-1">
              {issue.articles.map((a, i) => (
                <div key={`${a.law}-${a.article}-${i}`} className="text-[11.5px] leading-relaxed text-white/55">
                  <span className="text-white/75">《{a.law}》{a.article}</span>
                  {a.role && <span className="ml-1.5 text-[10.5px] text-white/35">{a.role}</span>}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </details>
  );
}
