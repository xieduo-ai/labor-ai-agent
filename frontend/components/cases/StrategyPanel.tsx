"use client";

import type { CaseStrategy } from "@/lib/cases";
import { Badge, Card, RISK, money } from "./shared";

/** 策略卡：金额来自后端 claim_plan / settlement，前端只展示，不做任何相加。 */
export function StrategyPanel({ strategy }: { strategy: CaseStrategy }) {
  const risk = RISK[strategy.risk.level] ?? RISK["无"];
  const score = Math.max(0, Math.min(100, strategy.risk.score));
  const { claim_plan: plan, settlement } = strategy;
  const noPrimary = plan.primary.length === 0;
  const noRange = settlement.low === 0 && settlement.high === 0;

  return (
    <Card
      title="处理策略"
      extra={<span className="text-[11px] text-white/35">只读策略，不落库</span>}
    >
      <p className="text-[13px] leading-relaxed text-white/85">{strategy.headline}</p>

      <div className="mt-4 flex flex-wrap items-center gap-3">
        <Badge tone={risk.tone}>{risk.label}</Badge>
        <span className="text-[12px] text-white/55">{strategy.risk.score} 分</span>
        <div className="h-1.5 min-w-[140px] flex-1 overflow-hidden rounded-full bg-white/10">
          <div className={`h-full rounded-full ${risk.bar}`} style={{ width: `${score}%` }} />
        </div>
      </div>

      <div className="mt-5 grid gap-3 md:grid-cols-2">
        <div className="rounded-xl border border-white/10 bg-white/[0.03] p-4">
          <div className="text-[11px] text-white/45">主方案合计</div>
          <div className="mt-1 text-xl font-semibold text-amber-300">
            {noPrimary ? "无金钱请求" : money(plan.total_primary)}
          </div>
          <div className="mt-2 space-y-1">
            {plan.primary.length === 0 && (
              <div className="text-[11.5px] text-white/40">暂无可主张的主方案</div>
            )}
            {plan.primary.map((item) => (
              <div key={item.amount_id} className="flex items-baseline justify-between gap-2 text-[12px]">
                <span className="text-white/65">{item.label}</span>
                <span className="shrink-0 text-white/80">{money(item.amount)}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-xl border border-white/10 bg-white/[0.03] p-4">
          <div className="text-[11px] text-white/45">备选方案合计（备选，不与主方案相加）</div>
          <div className="mt-1 text-xl font-semibold text-white/75">
            {plan.alternates.length === 0 ? "—" : money(plan.total_alternates)}
          </div>
          <div className="mt-2 space-y-1">
            {plan.alternates.length === 0 && (
              <div className="text-[11.5px] text-white/40">暂无备选方案</div>
            )}
            {plan.alternates.map((item) => (
              <div key={item.amount_id} className="flex items-baseline justify-between gap-2 text-[12px]">
                <span className="text-white/65">{item.label}</span>
                <span className="shrink-0 text-white/80">{money(item.amount)}</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="mt-3 rounded-xl border border-white/10 bg-white/[0.03] p-4">
        <div className="text-[11px] text-white/45">可主张区间</div>
        <div className="mt-1 text-[15px] font-medium text-white/85">
          {noRange ? "无金钱请求（合法解除 / 无补偿情形）" : <>{money(settlement.low)} – {money(settlement.high)}</>}
        </div>
        {settlement.basis && (
          <p className="mt-1 text-[11.5px] leading-relaxed text-white/50">{settlement.basis}</p>
        )}
      </div>

      {plan.notes.length > 0 && (
        <ul className="mt-3 space-y-1 text-[11.5px] leading-relaxed text-white/50">
          {plan.notes.map((n, i) => (
            <li key={i}>· {n}</li>
          ))}
        </ul>
      )}

      {strategy.risk.actions.length > 0 && (
        <div className="mt-4">
          <div className="mb-1.5 text-[11px] font-medium tracking-wide text-white/45">建议动作</div>
          <ul className="space-y-1 text-[12px] leading-relaxed text-white/65">
            {strategy.risk.actions.map((a, i) => (
              <li key={i} className="flex gap-2">
                <span className="text-amber-400/70">{i + 1}.</span>
                <span>{a}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  );
}
