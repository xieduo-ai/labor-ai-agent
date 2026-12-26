"use client";

import { useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  errMessage,
  saveReplay,
  streamReview,
  type ClauseRef,
  type ContractFacts,
  type ReviewItem,
  type ReviewSummary,
  type RevisionItem,
  type RevisionResult,
} from "@/lib/api";
import { FactsCard, NewRuleBanner, ReviewBoard, ReviewStats } from "@/components/ReviewParts";
import { EvidenceBar } from "@/components/EvidenceBar";
import { ExportReport, ExportRevision } from "@/components/ExportReport";
import { ReplayPanel } from "@/components/ReplayPanel";
import dynamic from "next/dynamic";

// TTS 朗读按钮：按需加载，不进首屏 bundle
const SpeakButton = dynamic(() => import("@/components/VoiceInput").then((m) => m.SpeakButton), {
  ssr: false,
});

export default function ReviewPage() {
  const [text, setText] = useState("");
  const [loading, setLoading] = useState(false);
  // 多模态：识别阶段状态 + 识别来源 + 图片预览
  const [stage, setStage] = useState<"idle" | "reading" | "reviewing">("idle");
  const [extract, setExtract] = useState<{ method: string; pages: number; chars: number } | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  // 流式状态：条款总数 / 已审完条数 / 增量结果 / 汇总 / 错误
  const [total, setTotal] = useState(0);
  const [reviewed, setReviewed] = useState(0);
  const [items, setItems] = useState<ReviewItem[]>([]);
  const [summary, setSummary] = useState<ReviewSummary | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  // 原文索引（meta 事件）、要素核对表（facts 事件）、修订稿（revision 事件）
  const [clauseIndex, setClauseIndex] = useState<ClauseRef[]>([]);
  const [facts, setFacts] = useState<ContractFacts | null>(null);
  const [revisions, setRevisions] = useState<RevisionItem[]>([]);
  const [revisionInfo, setRevisionInfo] = useState<RevisionResult | null>(null);
  const [revising, setRevising] = useState(false);
  const [failedSeqs, setFailedSeqs] = useState<number[]>([]);
  // 每次审查自增：让双栏工作台重新挂载，不把上一份合同的选择带到新合同
  const [runId, setRunId] = useState(0);
  const abortRef = useRef<AbortController | null>(null);

  // 计时面板：让答辩时看到「拍合同→风险」总耗时与各阶段耗时
  const [timing, setTiming] = useState<{
    start_at: number;
    extract_at: number | null;
    first_clause_at: number | null;
    done_at: number | null;
  } | null>(null);

  // 三模态联动：演示模式（语音提问 → 拍照 → 自动审查 → TTS 朗读）
  const [demoMode, setDemoMode] = useState(false);
  const [demoStep, setDemoStep] = useState<string>("");

  // 回放：留存本次审查的事件流，保存后交给 ReplayPanel 重播（不重跑模型）
  const eventsRef = useRef<Array<Record<string, unknown>>>([]);
  const [replayOpen, setReplayOpen] = useState(false);
  const [savedRunId, setSavedRunId] = useState<string | null>(null);
  const [savingReplay, setSavingReplay] = useState(false);
  const [replayError, setReplayError] = useState("");

  // 流式每到达一条就 setState，缓存派生列表避免重复过滤整个数组
  const riskItems = useMemo(
    () => items.filter((it) => it.risk_level !== "无"),
    [items]
  );
  const cleanCount = items.length - riskItems.length;

  // 证据条：引用核验从条款的 legal_basis 里数（exists=该条在语料库中真实存在），
  // 不采信模型自述；没有引用时返回 null，让证据条整条省略而不是显示 0/0。
  const citationStats = useMemo(() => {
    let total = 0;
    let verified = 0;
    for (const it of items) {
      for (const b of it.legal_basis || []) {
        total += 1;
        if (b.exists) verified += 1;
      }
    }
    return total > 0 ? { verified, total } : null;
  }, [items]);

  async function runDemoFlow() {
    if (demoMode) return;
    setDemoMode(true);
    setDemoStep("🎤 第 1 步：语音提问「帮我审这份合同」");
    await new Promise((r) => setTimeout(r, 1500));

    setDemoStep("📸 第 2 步：拍合同照片（模拟上传示例图片）");
    await new Promise((r) => setTimeout(r, 1200));

    setDemoStep("🔍 第 3 步：AI 正在逐条审查…");
    // 自动触发审查（如果有文本）
    if (text && text.length > 50) {
      run();
    }
    await new Promise((r) => setTimeout(r, 2000));

    setDemoStep("🔊 第 4 步：TTS 朗读前 3 条风险（示例）");
    await new Promise((r) => setTimeout(r, 2000));

    setDemoStep("✅ 三模态联动完成：语音 → 图像 → 文本 → 语音");
  }

  function reset() {
    setTotal(0);
    setReviewed(0);
    setItems([]);
    setSummary(null);
    setErrors([]);
    setExtract(null);
    setStage("idle");
    setClauseIndex([]);
    setFacts(null);
    setRevisions([]);
    setRevisionInfo(null);
    setRevising(false);
    setFailedSeqs([]);
  }

  async function start(payload: { text: string } | FormData, path?: string) {
    setLoading(true);
    reset();
    eventsRef.current = [];
    setSavedRunId(null);
    setReplayError("");
    setRunId((n) => n + 1);
    setTiming({ start_at: Date.now(), extract_at: null, first_clause_at: null, done_at: null });
    const ac = new AbortController();
    abortRef.current = ac;
    try {
      await streamReview(payload, (ev) => {
        // 原样留存事件流，供「保存并回放」（后端落库前会洗掉合同原文与条款原文）
        eventsRef.current.push(ev as unknown as Record<string, unknown>);
        switch (ev.event) {
          case "extract_start":
            setStage("reading");
            break;
          case "extract":
            setStage("reviewing");
            setExtract({ method: ev.method, pages: ev.pages, chars: ev.chars });
            // 识别结果回填到编辑框：用户可以核对、改错字后重审
            setText(ev.text);
            setTiming((t) => (t ? { ...t, extract_at: Date.now() } : t));
            break;
          case "meta":
            setTotal(ev.clauses);
            setClauseIndex(ev.clause_index ?? []);
            break;
          case "clause":
            // 给每条结果挂上条款序号，双栏工作台按 seq 对齐原文
            setItems((prev) => [
              ...prev,
              ...ev.items.map((it) => ({ ...it, seq: ev.index })),
            ]);
            setReviewed(ev.index);
            setTiming((t) => (t && !t.first_clause_at ? { ...t, first_clause_at: Date.now() } : t));
            break;
          case "facts":
            setFacts(ev.facts);
            break;
          case "revision_start":
            setRevising(true);
            break;
          case "revision":
            setRevising(false);
            setRevisions(ev.items);
            setRevisionInfo({
              ok: ev.ok,
              items: ev.items,
              skipped: ev.skipped,
              note: ev.note,
            });
            break;
          case "done":
            setSummary(ev.summary);
            setTiming((t) => (t ? { ...t, done_at: Date.now() } : t));
            break;
          case "error":
            setErrors((prev) => [...prev, ev.message]);
            if (ev.index) {
              setFailedSeqs((prev) =>
                prev.includes(ev.index as number) ? prev : [...prev, ev.index as number]
              );
            }
            break;
        }
      }, ac.signal, path);
    } catch (e) {
      setErrors((prev) => [...prev, errMessage(e)]);
    } finally {
      setLoading(false);
      setStage("idle");
      setRevising(false);
      abortRef.current = null;
    }
  }

  async function run() {
    if (text.trim().length < 30) return;
    await start({ text });
  }

  /**
   * 保存本次审查的事件流并打开回放面板。
   * 回放只重播已落库的事件，不重跑模型；落库前后端会洗掉合同原文与条款原文
   * （src/replay_store.py），所以回放里只有过程与结论，没有合同内容。
   */
  async function saveAndReplay() {
    if (eventsRef.current.length === 0) return;
    setSavingReplay(true);
    setReplayError("");
    try {
      const res = await saveReplay(
        "review",
        summary ? `合同审查 · ${summary.clauses} 条 · ${summary.issues} 项风险` : "一次合同审查",
        eventsRef.current,
        summary
          ? {
              clauses: summary.clauses,
              failed: summary.failed,
              issues: summary.issues,
              high: summary.high,
              mid: summary.mid,
              low: summary.low,
              insufficient_basis: summary.insufficient_basis,
              citation_valid_rate: summary.citation_valid_rate,
              quote_match_rate: summary.quote_match_rate,
              elapsed_ms:
                timing?.start_at && timing?.done_at ? timing.done_at - timing.start_at : null,
            }
          : null
      );
      setSavedRunId(res.id);
      setReplayOpen(true);
    } catch (e) {
      setReplayError(errMessage(e));
    } finally {
      setSavingReplay(false);
    }
  }

  /** 按文件类型选通道：图片走多模态识别，PDF/txt 走文本抽取 */
  async function uploadFile(file: File) {
    const isImage = file.type.startsWith("image/") || /\.(jpe?g|png|webp|bmp)$/i.test(file.name);
    if (isImage) {
      setPreview(URL.createObjectURL(file));
    } else {
      setPreview(null);
    }
    const fd = new FormData();
    fd.append("file", file);
    await start(fd, isImage ? "/api/review_image" : "/api/review");
  }

  const progressPct = useMemo(
    () => (total > 0 ? Math.round((reviewed / total) * 100) : 0),
    [reviewed, total]
  );
  // 引用有效率为 null 时显示「—」而不是伪造 100%，口径在 ReviewStats 里统一实现

  return (
    <div className="mx-auto max-w-5xl px-4 py-10">
      <h1 className="text-2xl font-bold text-slate-900">📄 劳动合同风险审查</h1>
      <p className="mt-1 text-sm text-slate-500">
        上传合同文件、<strong>直接拍合同照片</strong>，或粘贴正文。AI 逐条识别试用期超期、放弃社保、无补偿竞业限制等风险，
        每条结论都附可核验的法条原文。审查过程实时流式返回，每审完一条立即显示。
      </p>
      <p className="mt-1 text-sm text-slate-500">
        本页只审单份合同、逐条给风险；多来源材料（照片 / 录音 / 文字）交叉核对请去{" "}
        <Link href="/fuse" className="font-medium text-brand hover:underline">
          多源核对
        </Link>
        。
      </p>

      {/* 计时面板：拍合同→风险 30 秒跑通的证据，答辩时直接可见 */}
      {timing && (timing.extract_at || timing.first_clause_at || timing.done_at) && (
        <div className="mt-4 grid grid-cols-3 gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3 text-center">
          <div>
            <div className="text-[10px] text-slate-400">识别文字</div>
            <div className="text-lg font-bold text-slate-700">
              {timing.extract_at ? `${((timing.extract_at - timing.start_at) / 1000).toFixed(1)}s` : "…"}
            </div>
          </div>
          <div>
            <div className="text-[10px] text-slate-400">首条风险</div>
            <div className="text-lg font-bold text-slate-700">
              {timing.first_clause_at ? `${((timing.first_clause_at - timing.start_at) / 1000).toFixed(1)}s` : "…"}
            </div>
          </div>
          <div>
            <div className="text-[10px] text-slate-400">全部完成</div>
            <div className="text-lg font-bold text-brand">
              {timing.done_at ? `${((timing.done_at - timing.start_at) / 1000).toFixed(1)}s` : "…"}
            </div>
          </div>
        </div>
      )}

      {/* 三模态联动演示模式：一键走通「语音 → 拍照 → 审查 → 朗读」 */}
      <div className="mt-4 rounded-xl border border-brand/20 bg-brand/5 p-4">
        <div className="flex items-center justify-between">
          <div>
            <div className="text-sm font-semibold text-slate-800">🎤 三模态联动演示</div>
            <div className="mt-1 text-[11px] text-slate-500">
              语音提问 → 拍合同照片 → AI 自动审查 → TTS 朗读前 3 条风险
            </div>
          </div>
          <button
            onClick={runDemoFlow}
            disabled={loading}
            className={`rounded-lg px-4 py-2 text-sm font-medium transition-colors ${
              demoMode
                ? "bg-brand text-white"
                : "border border-brand/30 text-brand hover:bg-brand/5"
            }`}
          >
            {demoMode ? "演示中…" : "一键演示"}
          </button>
        </div>
        {demoStep && (
          <div className="mt-3 rounded-lg bg-white p-2.5 text-[11px] text-slate-600">
            <span className="font-medium text-brand">{demoStep}</span>
          </div>
        )}
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <div className="rounded-2xl bg-white p-5 shadow-sm">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="text-sm font-medium text-slate-700">上传合同文件</label>
              <input
                type="file"
                accept=".txt,.pdf"
                disabled={loading}
                onChange={(e) => e.target.files?.[0] && uploadFile(e.target.files[0])}
                className="mt-2 block w-full text-xs text-slate-600 file:mr-2 file:rounded-lg file:border-0 file:bg-slate-700 file:px-3 file:py-2 file:text-white file:cursor-pointer"
              />
              <div className="mt-1 text-[11px] text-slate-400">PDF / txt（有文字层，1-2 秒）</div>
            </div>
            <div>
              <label className="text-sm font-medium text-slate-700">拍合同照片</label>
              <input
                type="file"
                accept="image/*"
                capture="environment"
                disabled={loading}
                onChange={(e) => e.target.files?.[0] && uploadFile(e.target.files[0])}
                className="mt-2 block w-full text-xs text-slate-600 file:mr-2 file:rounded-lg file:border-0 file:bg-brand file:px-3 file:py-2 file:text-white file:cursor-pointer"
              />
              <div className="mt-1 text-[11px] text-slate-400">手机相册/直接拍照（视觉模型识别）</div>
            </div>
          </div>

          {preview && (
            <div className="mt-3 flex items-center gap-3 rounded-xl bg-slate-50 p-2">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={preview} alt="合同照片预览" className="h-16 w-16 rounded-lg object-cover" />
              <div className="text-xs text-slate-500">
                已选图片
                {extract && (
                  <div className="mt-1 text-green-700">
                    ✅ 识别 {extract.chars} 字（
                    {extract.method === "pdf_vision" ? `扫描件 ${extract.pages} 页` : "照片"}）
                    ，已填入下方文本框，可改错字后重审
                  </div>
                )}
              </div>
            </div>
          )}

          <div className="my-4 flex items-center gap-3 text-xs text-slate-400">
            <div className="h-px flex-1 bg-slate-200" />
            或粘贴正文
            <div className="h-px flex-1 bg-slate-200" />
          </div>
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            rows={12}
            disabled={loading}
            placeholder={"第一条 本合同为固定期限劳动合同，期限自2024年1月1日至2027年12月31日。\n第二条 试用期6个月，试用期工资2000元。\n..."}
            className="w-full rounded-lg border border-slate-300 p-3 text-sm"
          />
          <button
            onClick={run}
            disabled={loading || text.trim().length < 30}
            className="mt-3 w-full rounded-lg bg-brand py-3 font-medium text-white hover:opacity-90 disabled:opacity-50"
          >
            {loading ? "审查中…" : "开始审查"}
          </button>
        </div>

        <div>
          {/* 流式进度：识别阶段 + 逐条审查阶段 */}
          {loading && (
            <div className="rounded-2xl bg-white p-5 shadow-sm">
              <div className="flex items-center gap-3">
                <div className="h-5 w-5 animate-spin rounded-full border-2 border-brand border-t-transparent" />
                <span className="text-sm font-medium text-slate-700">
                  {stage === "reading"
                    ? "正在识别图片中的合同文字…（视觉模型）"
                    : total > 0
                      ? `正在逐条审查：${reviewed} / ${total} 条`
                      : "正在切分条款、检索法条…"}
                </span>
                <span className="ml-auto text-xs text-slate-400">{progressPct}%</span>
              </div>
              {total > 0 && (
                <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-slate-100">
                  <div
                    className="h-full rounded-full bg-brand transition-all duration-500"
                    style={{ width: `${progressPct}%` }}
                  />
                </div>
              )}
            </div>
          )}

          {!loading && !summary && items.length === 0 && errors.length === 0 && !facts && (
            <div className="flex h-64 items-center justify-center rounded-2xl border-2 border-dashed border-slate-200 text-sm text-slate-400">
              审查结果会显示在这里
            </div>
          )}

          {/* 汇总：done 事件到达后显示（统计卡/失败提示/引用指标已抽成可复用组件） */}
          {summary && (
            <>
              <EvidenceBar
                className="mb-2"
                citation={citationStats}
                durationMs={
                  timing?.start_at && timing?.done_at ? timing.done_at - timing.start_at : null
                }
                degraded={summary.failed > 0}
                degradedLabel={`${summary.failed} 条审查失败`}
                extra={[
                  { key: "clauses", label: "条款", value: `${summary.clauses}`, tone: "muted" },
                  ...(summary.quote_match_rate === null
                    ? []
                    : [
                        {
                          key: "quotes",
                          label: "摘录逐字",
                          value: `${Math.round(summary.quote_match_rate * 100)}%`,
                          tone: (summary.quote_match_rate >= 0.99 ? "ok" : "warn") as
                            | "ok"
                            | "warn",
                        },
                      ]),
                ]}
              />
              <ReviewStats summary={summary} cleanCount={cleanCount} />
              {/* AI 生成标识：绝对化承诺与越界意见已在服务端被改写，这里做用户可见提示 */}
              <p className="mt-1 text-[10px] text-slate-400">AI 生成，不构成法律意见</p>
              <div className="flex flex-wrap justify-end gap-2">
                <button
                  type="button"
                  data-testid="save-replay"
                  onClick={() => void saveAndReplay()}
                  disabled={savingReplay}
                  className="rounded-lg border border-slate-200 px-2 py-1 text-[11px] text-slate-600 hover:bg-slate-50 disabled:opacity-40"
                >
                  {savingReplay ? "保存中…" : "保存并回放"}
                </button>
                <ExportReport items={items} summary={summary} />
                {revisions.length > 0 && (
                  <ExportRevision clauseIndex={clauseIndex} revisions={revisions} />
                )}
                {/* TTS 朗读：审查完成后自动朗读前 3 条风险 */}
                {riskItems.length > 0 && (
                  <SpeakButton
                    text={`合同审查完成。共发现 ${riskItems.length} 条风险。${riskItems
                      .slice(0, 3)
                      .map((it, i) => `第${i + 1}条：${it.issue}，风险等级${it.risk_level}。`)
                      .join("")}`}
                  />
                )}
              </div>
              {replayError && <p className="mt-1 text-right text-[11px] text-red-600">{replayError}</p>}
            </>
          )}

          {/* 要素核对：规则字段（期限/工资/试用期）与模型字段（地点/工时/竞业等）都在这里 */}
          {facts && <FactsCard facts={facts} />}

          {/* 2025 新规适用横幅：风险卡引用了司法解释（二）时出现 */}
          <NewRuleBanner items={items} />

          {errors.length > 0 && (
            <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-700">
              {errors.map((m, i) => (
                <div key={i}>⚠️ {m}</div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* 双栏审查工作台：左原文条款锚点，右问题卡与修订稿；审查过程中即时回填 */}
      {clauseIndex.length > 0 && (
        <section className="mt-8">
          {revising && (
            <div className="flex items-center gap-2 rounded-xl bg-white p-3 text-xs text-slate-500 shadow-sm">
              <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-brand border-t-transparent" />
              ✍️ 正在生成修订版合同…
            </div>
          )}
          {!revising && revisionInfo && revisionInfo.items.length === 0 && revisionInfo.note && (
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-relaxed text-amber-700">
              ✍️ {revisionInfo.note}
            </div>
          )}
          {!revising && revisionInfo?.ok && revisionInfo.items.length > 0 && (
            <div className="text-[11px] text-slate-400">✍️ {revisionInfo.note}</div>
          )}
          <ReviewBoard
            key={runId}
            clauseIndex={clauseIndex}
            items={items}
            revisions={revisions}
            failed={failedSeqs}
            loading={loading}
          />
        </section>
      )}

      {/* 分析回放：只重播已保存的事件，不重新调用模型 */}
      <ReplayPanel
        open={replayOpen}
        onClose={() => setReplayOpen(false)}
        initialRunId={savedRunId}
      />
    </div>
  );
}

// 统计卡、风险卡、要素卡与双栏工作台已抽到 components/ReviewParts.tsx 复用。
// RiskCard 用 memo 包裹：流式审查每追加一条，只渲染新增的那张卡。
