"use client";

import type { CaseEvidence } from "@/lib/cases";
import { Badge, Card, EVIDENCE_STATUS, metaOf } from "./shared";

interface EvidencePanelProps {
  evidence: CaseEvidence[];
  busyKey: string | null;
  onChange: (key: string, status: string) => void;
}

/** 证据卡：勾选持有状态后由后端重算要件与金额。 */
export function EvidencePanel({ evidence, busyKey, onChange }: EvidencePanelProps) {
  return (
    <Card title="证据">
      {evidence.length === 0 ? (
        <div className="text-[11.5px] text-white/35">暂无需要核对的证据</div>
      ) : (
        <div className="space-y-1.5">
          {evidence.map((item) => {
            const status = metaOf(EVIDENCE_STATUS, item.status);
            const busy = busyKey === item.key;
            return (
              <div
                key={item.key}
                className="flex flex-wrap items-center gap-2 rounded-lg bg-white/[0.03] px-3 py-2"
              >
                <span className="text-[12px] text-white/75">{item.label}</span>
                <Badge tone={status.tone}>{status.label}</Badge>
                {busy && <span className="text-[10.5px] text-white/35">重算中…</span>}
                <select
                  value={EVIDENCE_STATUS[item.status] ? item.status : "missing"}
                  disabled={busy}
                  onChange={(e) => onChange(item.key, e.target.value)}
                  className="ml-auto rounded-lg border border-white/10 bg-[#0b1728] px-2 py-1 text-[11px] text-white/75 outline-none focus:border-amber-400/50 disabled:opacity-40"
                >
                  {Object.entries(EVIDENCE_STATUS).map(([key, meta]) => (
                    <option key={key} value={key}>
                      {meta.label}
                    </option>
                  ))}
                </select>
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}
