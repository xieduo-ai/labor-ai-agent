"use client";

import type { CaseAmount } from "@/lib/cases";
import { Badge, Card, money } from "./shared";

/** 金额卡：金额为 0 表示合法解除无补偿，显示「不适用」而不是 ¥0。 */
export function AmountList({ amounts }: { amounts: CaseAmount[] }) {
  return (
    <Card title={`金额（${amounts.length}）`}>
      <div className="space-y-3">
        {amounts.map((amount) => {
          const notApplicable = amount.result === 0;
          return (
            <div
              key={amount.amount_id}
              className="rounded-xl border border-white/10 bg-white/[0.03] p-3"
            >
              <div className="flex flex-wrap items-baseline gap-2">
                <span className="text-[12.5px] text-white/80">{amount.label}</span>
                {notApplicable ? (
                  <Badge tone="gray">不适用 · 无经济补偿</Badge>
                ) : (
                  <span className="text-[15px] font-semibold text-amber-300">
                    {money(amount.result)}
                  </span>
                )}
              </div>
              <div className="mt-1 font-mono text-[11px] text-white/45">{amount.formula}</div>
              {amount.breakdown.length > 0 && (
                <table className="mt-2 w-full text-left text-[11px]">
                  <tbody>
                    {amount.breakdown.map((row, i) => (
                      <tr key={i} className="border-t border-white/5">
                        <td className="py-1 pr-3 text-white/55">{row.label}</td>
                        <td className="py-1 pr-3 text-right text-white/75">{row.value}</td>
                        <td className="py-1 text-right text-white/30">{row.law}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          );
        })}
      </div>
    </Card>
  );
}
