"use client";

import type { FuseCandidate, FuseSlot, FuseTable } from "@/lib/api";

/**
 * 事实表 + 来源标注 + 冲突提示。
 *
 * 三条展示原则：
 * - 每个值后面必须能看到「它来自哪一路、原话是什么」，否则这张表和模型编的没区别。
 * - 冲突不预先选中任何一方，值的位置直接写「待确认」，用户不点就一直空着。
 * - 未提及的槽位也列出来并且不淡化到看不见（对比度达标），因为「缺什么」本身是结论。
 */

const STATUS_TEXT: Record<FuseSlot["status"], string> = {
  single: "单来源",
  agreed: "多源一致",
  conflict: "待确认",
  resolved: "已确认",
  missing: "未提及",
};

const STATUS_CLASS: Record<FuseSlot["status"], string> = {
  single: "bg-slate-100 text-slate-700",
  agreed: "bg-emerald-50 text-emerald-700",
  conflict: "bg-amber-100 text-amber-800",
  resolved: "bg-sky-50 text-sky-700",
  missing: "bg-white text-slate-600",
};

function sourceChip(c: FuseCandidate) {
  return (
    <span
      key={`${c.source_id}-${c.quote}`}
      className="inline-flex max-w-full flex-col rounded-md border border-slate-200 bg-white px-1.5 py-0.5 text-[11px] leading-snug text-slate-600"
      title={c.quote}
    >
      <span className="font-medium text-slate-700">
        {c.kind_label}
        {c.timepoint !== null && c.timepoint !== undefined ? ` · 第 ${c.timepoint} 秒` : ""}
      </span>
      <span className="truncate">{c.quote || "（无原话）"}</span>
    </span>
  );
}

export function FactTablePanel({
  table,
  onDecide,
  deciding,
}: {
  table: FuseTable;
  onDecide: (slot: string, sourceId: string) => void;
  deciding: string | null;
}) {
  const openConflicts = table.slots.filter((s) => s.status === "conflict");

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
        <span className="rounded-full bg-slate-100 px-2 py-0.5">
          来源 {table.summary.sources} 路
        </span>
        <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-emerald-700">
          一致 {table.summary.agreed}
        </span>
        <span className="rounded-full bg-amber-100 px-2 py-0.5 text-amber-800">
          冲突 {table.summary.conflicts}
        </span>
        <span className="rounded-full bg-slate-100 px-2 py-0.5">
          未提及 {table.summary.missing}
        </span>
        {table.summary.dropped > 0 && (
          <span className="rounded-full bg-slate-100 px-2 py-0.5">
            重复帧合并 {table.summary.dropped}
          </span>
        )}
      </div>

      <div className="overflow-x-auto rounded-xl border border-slate-200">
        <table className="w-full min-w-[560px] border-collapse text-sm">
          <caption className="sr-only">多源事实表：每个槽位的结论与来源</caption>
          <thead>
            <tr className="bg-slate-50 text-left text-xs text-slate-600">
              <th scope="col" className="px-3 py-2 font-medium">事实项</th>
              <th scope="col" className="px-3 py-2 font-medium">结论</th>
              <th scope="col" className="px-3 py-2 font-medium">状态</th>
              <th scope="col" className="px-3 py-2 font-medium">来源与原话</th>
            </tr>
          </thead>
          <tbody>
            {table.slots.map((s) => (
              <tr key={s.key} className="border-t border-slate-100 align-top">
                <th scope="row" className="px-3 py-2 text-left font-medium text-slate-700">
                  {s.label}
                </th>
                <td className="px-3 py-2">
                  {s.display ? (
                    <span className="font-medium text-slate-900" data-testid={`value-${s.key}`}>
                      {s.display}
                    </span>
                  ) : (
                    <span className="text-slate-500">
                      {s.status === "conflict" ? "待用户确认" : "—"}
                    </span>
                  )}
                  {s.status === "resolved" && s.rejected && s.rejected.length > 0 && (
                    <div className="mt-1 text-[11px] text-slate-500">
                      已否决：{s.rejected.map((r) => r.display).join("；")}
                    </div>
                  )}
                </td>
                <td className="px-3 py-2">
                  <span className={`rounded px-1.5 py-0.5 text-[11px] ${STATUS_CLASS[s.status]}`}>
                    {STATUS_TEXT[s.status]}
                  </span>
                </td>
                <td className="px-3 py-2">
                  <div className="flex flex-wrap gap-1">
                    {s.candidates.length === 0 ? (
                      <span className="text-[11px] text-slate-500">所有来源都未提及</span>
                    ) : (
                      s.candidates.map(sourceChip)
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {openConflicts.length > 0 && (
        <div className="space-y-3">
          <h3 className="text-sm font-medium text-slate-800">
            需要你确认的冲突（{openConflicts.length}）
          </h3>
          {openConflicts.map((slot) => (
            <div
              key={slot.key}
              className="rounded-xl border border-amber-300 bg-amber-50/70 p-3"
              data-testid={`conflict-${slot.key}`}
            >
              <div className="text-sm font-medium text-amber-900">
                {slot.label}：{slot.candidates.map((c) => c.display).join(" ≠ ")}
              </div>
              <p className="mt-1 text-[11px] leading-snug text-amber-900/80">
                两个来源不一致，系统不会替你选。请核对原件后点选一条，写回事实表。
              </p>
              <ul className="mt-2 space-y-2">
                {slot.candidates.map((c) => (
                  <li
                    key={c.source_id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-white px-2.5 py-2"
                  >
                    <div className="min-w-0">
                      <div className="text-xs text-slate-600">
                        {c.kind_label}
                        {c.timepoint !== null && c.timepoint !== undefined
                          ? ` · 第 ${c.timepoint} 秒`
                          : ""}
                        {` · 置信度 ${c.confidence.toFixed(2)}`}
                      </div>
                      <div className="mt-0.5 text-sm text-slate-900">「{c.quote}」</div>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-medium text-slate-900">{c.display}</span>
                      <button
                        type="button"
                        disabled={deciding === slot.key}
                        onClick={() => onDecide(slot.key, c.source_id)}
                        className="rounded-lg bg-worker px-2.5 py-1 text-xs text-white hover:opacity-90 disabled:opacity-50"
                      >
                        {deciding === slot.key ? "写入中…" : "以这条为准"}
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}

      {openConflicts.length === 0 && table.summary.conflicts === 0 && table.summary.slots > 0 && (
        <p className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-700">
          所有来源在同一事实项上结论一致，没有需要人工裁决的冲突。
        </p>
      )}
    </div>
  );
}
