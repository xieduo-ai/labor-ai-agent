"use client";

import type { VersionItem } from "@/lib/cases";
import { Card } from "./shared";

interface VersionListProps {
  versions: VersionItem[];
  onRollback: (version: number) => void;
}

/** 版本卡：回滚会追加新版本，历史版本仍保留。 */
export function VersionList({ versions, onRollback }: VersionListProps) {
  return (
    <Card title="版本">
      {versions.length === 0 ? (
        <div className="text-[11.5px] text-white/35">暂无版本记录</div>
      ) : (
        <ul className="space-y-1.5">
          {versions.map((version) => (
            <li
              key={version.version}
              className="flex flex-wrap items-center gap-2 rounded-lg bg-white/[0.03] px-3 py-2"
            >
              <span className="text-[12px] font-medium text-white/80">v{version.version}</span>
              <span className="text-[11px] text-white/45">{version.action}</span>
              <span className="ml-auto text-[10.5px] text-white/30">{version.created_at}</span>
              <button
                type="button"
                onClick={() => onRollback(version.version)}
                className="rounded border border-white/15 px-2 py-0.5 text-[10.5px] text-white/60 transition-colors hover:border-white/30 hover:text-white/90"
              >
                回滚到此版本
              </button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
