"use client";

import { useState } from "react";
import {
  createDocument,
  documentExportUrl,
  DOC_TYPES,
  type CaseDocument,
  type DocumentClarify,
} from "@/lib/cases";
import { errMessage } from "@/lib/api";
import { Badge, Card, DOC_TYPE_LABEL } from "./shared";

/**
 * 文书生成：先生成前的「关键事实核对」，再出文书。
 *
 * 流程刻意分两步：
 *   1. precheck —— 后端复用 fact_slots.next_clarify 返回最该问的一个问题，
 *      有缺口就先停下来问，不生成、不落库；
 *   2. 用户可以选择去补事实（续办），或明确要求「先出草稿」，缺项写「待补充」。
 * 结果用 pre 原样展示，便于逐字核对，不做 Markdown 渲染。
 */
export function DocumentPanel({
  caseId,
  documents,
  narrative,
  onSaved,
  onError,
  onNeedFacts,
}: {
  caseId: string;
  documents: CaseDocument[];
  narrative?: string;
  onSaved: () => Promise<void>;
  onError: (message: string) => void;
  onNeedFacts?: () => void;
}) {
  const [docType, setDocType] = useState<string>(DOC_TYPES[0].value);
  const [generating, setGenerating] = useState(false);
  const [generated, setGenerated] = useState<CaseDocument | null>(null);
  const [clarify, setClarify] = useState<DocumentClarify | null>(null);
  const [copyState, setCopyState] = useState("");

  async function generate(force = false) {
    setCopyState("");
    setGenerating(true);
    onError("");
    try {
      if (!force) {
        const pre = await createDocument(caseId, docType, {
          precheck: true,
          message: narrative,
        });
        if (pre.clarify) {
          setClarify(pre.clarify);
          setGenerated(null);
          return;
        }
      }
      const res = await createDocument(caseId, docType, {
        message: narrative,
        polish: true,
      });
      if (res.document) {
        setClarify(res.clarify);
        setGenerated(res.document);
        await onSaved();
      }
    } catch (e) {
      onError(errMessage(e));
    } finally {
      setGenerating(false);
    }
  }

  async function copy() {
    if (!generated) return;
    try {
      await navigator.clipboard.writeText(generated.content);
      setCopyState("已复制全文");
      return;
    } catch {
      // 剪贴板 API 在非安全上下文会被浏览器禁用，退回到选中文本再复制
    }
    try {
      const area = document.createElement("textarea");
      area.value = generated.content;
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      const ok = document.execCommand("copy");
      document.body.removeChild(area);
      setCopyState(ok ? "已复制全文" : "复制失败，请手动选择文本");
    } catch {
      setCopyState("复制失败，请手动选择文本");
    }
  }

  return (
    <Card title="文书生成">
      <div className="flex flex-wrap items-center gap-2">
        <select
          value={docType}
          onChange={(e) => setDocType(e.target.value)}
          className="rounded-lg border border-white/10 bg-[#0b1728] px-3 py-2 text-[12.5px] text-white/85 outline-none focus:border-amber-400/50"
        >
          {DOC_TYPES.map((t) => (
            <option key={t.value} value={t.value}>
              {t.label}
            </option>
          ))}
        </select>
        <button
          type="button"
          onClick={() => void generate()}
          disabled={generating}
          className="rounded-lg border border-amber-400/40 bg-amber-400/10 px-4 py-2 text-[12.5px] font-medium text-amber-300 transition-colors hover:bg-amber-400/20 disabled:opacity-40"
        >
          {generating ? "生成中…" : "生成文书"}
        </button>
        <span className="text-[11px] text-white/35">
          金额取自计算器，条号取自闭集；缺关键事实会先追问
        </span>
        {copyState && <span className="text-[11px] text-white/45">{copyState}</span>}
      </div>

      {clarify && (
        <div className="mt-4 rounded-xl border border-amber-400/30 bg-amber-400/10 px-4 py-3">
          <div className="text-[12px] font-medium text-amber-200">
            生成前先确认一项事实：{clarify.label}
          </div>
          <p className="mt-1 text-[12px] leading-relaxed text-amber-100/85">{clarify.question}</p>
          <div className="mt-2 flex flex-wrap gap-2">
            {onNeedFacts && (
              <button
                type="button"
                onClick={onNeedFacts}
                className="rounded-lg border border-amber-400/45 px-3 py-1 text-[11.5px] text-amber-200 transition-colors hover:bg-amber-400/15"
              >
                去补充事实
              </button>
            )}
            <button
              type="button"
              onClick={() => void generate(true)}
              disabled={generating}
              className="rounded-lg border border-white/20 px-3 py-1 text-[11.5px] text-white/70 transition-colors hover:border-white/35 hover:text-white/90 disabled:opacity-40"
            >
              先出草稿（缺项写「待补充」）
            </button>
          </div>
        </div>
      )}

      {generated && (
        <div className="mt-4">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div className="text-[12px] text-white/70">
              {generated.title}
              <span className="ml-2 text-[10.5px] text-white/35">v{generated.version}</span>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <a
                href={documentExportUrl(caseId, generated.document_id, "md")}
                className="rounded-lg border border-amber-400/35 px-3 py-1 text-[11px] text-amber-300/90 transition-colors hover:border-amber-400/60 hover:text-amber-200"
              >
                下载 Markdown
              </a>
              <a
                href={documentExportUrl(caseId, generated.document_id, "docx")}
                className="rounded-lg border border-white/15 px-3 py-1 text-[11px] text-white/65 transition-colors hover:border-white/30 hover:text-white/90"
              >
                导出 Word
              </a>
              <button
                type="button"
                onClick={() => void copy()}
                className="rounded-lg border border-white/15 px-3 py-1 text-[11px] text-white/65 transition-colors hover:border-white/30 hover:text-white/90"
              >
                复制全文
              </button>
            </div>
          </div>
          <pre className="max-h-[520px] overflow-auto whitespace-pre-wrap rounded-xl border border-white/10 bg-black/20 p-4 text-[12px] leading-relaxed text-white/75">
            {generated.content}
          </pre>
          {generated.notes && (
            <p className="mt-2 text-[11px] leading-relaxed text-white/40">{generated.notes}</p>
          )}
        </div>
      )}

      <div className="mt-4">
        <div className="mb-2 text-[11px] font-medium tracking-wide text-white/45">
          案件已有文书（{documents.length}）
        </div>
        {documents.length === 0 ? (
          <div className="text-[11.5px] text-white/35">尚未生成文书</div>
        ) : (
          <ul className="space-y-1.5">
            {documents.map((d) => (
              <li
                key={d.document_id}
                className="flex flex-wrap items-center gap-2 rounded-lg bg-white/[0.03] px-3 py-2"
              >
                <span className="text-[12px] text-white/75">{d.title}</span>
                <Badge tone="gray">{DOC_TYPE_LABEL[d.doc_type] ?? d.doc_type}</Badge>
                <a
                  href={documentExportUrl(caseId, d.document_id, "md")}
                  className="text-[10.5px] text-amber-300/80 underline-offset-2 transition-colors hover:text-amber-200 hover:underline"
                >
                  Markdown
                </a>
                <a
                  href={documentExportUrl(caseId, d.document_id, "docx")}
                  className="text-[10.5px] text-amber-300/80 underline-offset-2 transition-colors hover:text-amber-200 hover:underline"
                >
                  Word
                </a>
                <span className="ml-auto text-[10.5px] text-white/35">
                  v{d.version} · {d.created_at}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}
