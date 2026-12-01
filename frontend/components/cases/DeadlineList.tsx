"use client";

import type { CaseDeadline } from "@/lib/cases";
import { Badge, Card, DEADLINE_STATUS, metaOf } from "./shared";

/** 期限卡：按过期 / 紧急 / 未到期着色。 */
export function DeadlineList({ deadlines }: { deadlines: CaseDeadline[] }) {
  return (
    <Card title={`期限（${deadlines.length}）`}>
      <div className="space-y-1.5">
        {deadlines.map((deadline) => {
          const status = metaOf(DEADLINE_STATUS, deadline.status);
          const rowTone =
            deadline.status === "expired"
              ? "border-red-400/25 bg-red-500/[0.06]"
              : deadline.status === "urgent"
                ? "border-amber-400/25 bg-amber-400/[0.06]"
                : "border-white/10 bg-white/[0.03]";
          const dayTone =
            deadline.status === "expired"
              ? "text-red-300"
              : deadline.status === "urgent"
                ? "text-amber-300"
                : "text-white/55";
          return (
            <div
              key={deadline.deadline_id}
              className={`flex flex-wrap items-center gap-2 rounded-lg border px-3 py-2 ${rowTone}`}
            >
              <span className="text-[12.5px] text-white/80">{deadline.label}</span>
              <Badge tone={status.tone}>{status.label}</Badge>
              <span className="ml-auto text-[11.5px] text-white/55">
                {deadline.due_date ?? "—"}
              </span>
              <span className={`w-[96px] text-right text-[11.5px] ${dayTone}`}>
                {deadline.days_left == null
                  ? "天数未知"
                  : deadline.days_left >= 0
                    ? `剩余 ${deadline.days_left} 天`
                    : `已超 ${Math.abs(deadline.days_left)} 天`}
              </span>
            </div>
          );
        })}
      </div>
    </Card>
  );
}
