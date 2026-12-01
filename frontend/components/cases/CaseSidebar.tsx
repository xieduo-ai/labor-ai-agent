"use client";

import type { CaseListItem } from "@/lib/cases";
import { Badge, CASE_STATUS } from "./shared";

interface CaseSidebarProps {
  items: CaseListItem[];
  query: string;
  listLoading: boolean;
  selectedId: string | null;
  onQueryChange: (value: string) => void;
  onRefresh: () => void;
  onSelect: (caseId: string) => void;
  onNew: () => void;
}

/** 案件列表侧栏：搜索、刷新、新建与选中。 */
export function CaseSidebar({
  items,
  query,
  listLoading,
  selectedId,
  onQueryChange,
  onRefresh,
  onSelect,
  onNew,
}: CaseSidebarProps) {
  return (
    <aside className="w-full shrink-0 border-b border-white/10 bg-[#0a1424] px-4 py-5 lg:w-[320px] lg:border-b-0 lg:border-r">
      <div className="flex items-center justify-between">
        <h1 className="text-[15px] font-semibold tracking-wide text-white/90">案件工作台</h1>
        <span className="text-[10.5px] text-white/35">{items.length} 个案件</span>
      </div>

      <div className="mt-4 flex gap-2">
        <input
          value={query}
          onChange={(e) => onQueryChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") onRefresh();
          }}
          placeholder="搜索标题 / 地区"
          className="min-w-0 flex-1 rounded-lg border border-white/10 bg-white/5 px-3 py-2 text-[12.5px] text-white outline-none placeholder:text-white/30 focus:border-amber-400/50"
        />
        <button
          type="button"
          onClick={onRefresh}
          disabled={listLoading}
          className="shrink-0 rounded-lg border border-white/15 px-3 py-2 text-[12px] text-white/65 transition-colors hover:border-white/30 hover:text-white/90 disabled:opacity-40"
        >
          {listLoading ? "刷新中" : "刷新"}
        </button>
      </div>

      <button
        type="button"
        onClick={onNew}
        className="mt-2 w-full rounded-lg border border-amber-400/40 bg-amber-400/10 px-3 py-2 text-[12.5px] font-medium text-amber-300 transition-colors hover:bg-amber-400/20"
      >
        新建案件
      </button>

      <div className="mt-4 space-y-2 lg:max-h-[calc(100vh-15rem)] lg:overflow-y-auto lg:pr-1">
        {!listLoading && items.length === 0 && (
          <div className="rounded-xl border border-dashed border-white/10 p-4 text-[11.5px] leading-relaxed text-white/35">
            暂无案件。点击「新建案件」，描述事实后由后端分析并保存。
          </div>
        )}
        {items.map((item) => {
          const active = item.case_id === selectedId;
          return (
            <button
              key={item.case_id}
              type="button"
              onClick={() => onSelect(item.case_id)}
              className={`w-full rounded-xl border p-3 text-left transition-colors ${
                active
                  ? "border-amber-400/40 bg-amber-400/[0.08]"
                  : "border-white/10 bg-white/[0.03] hover:border-white/20"
              }`}
            >
              <div className="flex items-start gap-2">
                <span className="min-w-0 flex-1 truncate text-[12.5px] font-medium text-white/85">
                  {item.title}
                </span>
                <Badge tone={item.status === "documented" ? "green" : "gray"}>
                  {CASE_STATUS[item.status] ?? item.status}
                </Badge>
              </div>
              <div className="mt-1.5 text-[10.5px] text-white/40">
                焦点 {item.summary.issues} · 金额 {item.summary.amounts} · 紧急期限{" "}
                {item.summary.urgent}
              </div>
              <div className="mt-1 text-[10px] text-white/30">{item.updated_at}</div>
            </button>
          );
        })}
      </div>
    </aside>
  );
}
