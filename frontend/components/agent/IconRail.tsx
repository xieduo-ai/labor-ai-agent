"use client";

interface IconRailProps {
  onNew: () => void;
  onTogglePanel: () => void;
  panelOpen: boolean;
}

/** 左侧极窄图标栏：对标产品那条 rail，只放真实有功能的入口 */
export function IconRail({ onNew, onTogglePanel, panelOpen }: IconRailProps) {
  return (
    <div className="hidden w-12 shrink-0 flex-col items-center gap-1 border-r border-slate-200 bg-slate-50 py-3 md:flex">
      <button
        onClick={onNew}
        title="新建对话"
        aria-label="新建对话"
        className="flex h-9 w-9 items-center justify-center rounded-lg text-slate-500 hover:bg-white hover:text-brand"
      >
        <span className="text-base leading-none">＋</span>
      </button>
      <button
        onClick={onTogglePanel}
        title="相关资料"
        aria-label="相关资料"
        className={`flex h-9 w-9 items-center justify-center rounded-lg hover:bg-white ${
          panelOpen ? "bg-white text-brand" : "text-slate-500 hover:text-brand"
        }`}
      >
        <span className="text-base leading-none">▤</span>
      </button>
    </div>
  );
}
