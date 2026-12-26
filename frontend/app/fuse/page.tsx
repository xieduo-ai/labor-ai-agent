"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback, useRef, useState } from "react";

import { FactTablePanel } from "@/components/fuse/FactTablePanel";
import { EvidenceBar } from "@/components/EvidenceBar";
import { ReplayPanel } from "@/components/ReplayPanel";
import { VideoPicker, type FrameShot } from "@/components/fuse/VideoFrames";
import {
  errMessage,
  resolveFuse,
  saveReplay,
  streamFuse,
  type FuseSourceInfo,
  type FuseTable,
} from "@/lib/api";

// 语音只按需加载：它带一整套 Web Audio 采样逻辑，不进首屏
const VoiceInput = dynamic(
  () => import("@/components/VoiceInput").then((m) => m.VoiceInput),
  { ssr: false }
);

interface PickedImage {
  id: string;
  file: File;
  preview: string;
}

interface ProgressRow {
  index: number;
  label: string;
  kind: string;
  status: "running" | "retry" | "done" | "error";
  detail: string;
}

const KIND_TEXT: Record<string, string> = {
  image: "图片",
  frame: "视频帧",
  audio: "语音",
  text: "文本",
};

export default function FusePage() {
  const [images, setImages] = useState<PickedImage[]>([]);
  const [frames, setFrames] = useState<FrameShot[]>([]);
  const [audioText, setAudioText] = useState("");
  const [statement, setStatement] = useState("");

  const [running, setRunning] = useState(false);
  const [progress, setProgress] = useState<ProgressRow[]>([]);
  const [sources, setSources] = useState<FuseSourceInfo[]>([]);
  const [table, setTable] = useState<FuseTable | null>(null);
  const [degraded, setDegraded] = useState(false);
  const [notes, setNotes] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [elapsed, setElapsed] = useState(0);
  const [deciding, setDeciding] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  // 回放：原样留存本次核对的事件流，保存后交给 ReplayPanel 重播（不重跑模型）
  const eventsRef = useRef<Array<Record<string, unknown>>>([]);
  const [replayOpen, setReplayOpen] = useState(false);
  const [savedRunId, setSavedRunId] = useState<string | null>(null);
  const [savingReplay, setSavingReplay] = useState(false);
  const [replayError, setReplayError] = useState("");

  const total = images.length + frames.length + (audioText.trim() ? 1 : 0) +
    (statement.trim() ? 1 : 0);

  const upsert = useCallback((row: ProgressRow) => {
    setProgress((prev) => {
      const i = prev.findIndex((p) => p.index === row.index);
      if (i === -1) return [...prev, row];
      const next = prev.slice();
      const prevRow = next[i];
      // 后续事件（完成/失败）不带 kind，保留开始时的类型用于展示；
      // 重试过的来源在最终状态里也标明，否则「重试」这一动作在界面上会消失
      const detail =
        row.status === "error" && prevRow.status === "retry" && !row.detail.includes("重试")
          ? `${row.detail}（已重试 1 次）`
          : row.detail;
      next[i] = { ...prevRow, ...row, detail, kind: row.kind || prevRow.kind };
      return next;
    });
  }, []);

  async function submit() {
    if (running) return;
    if (total === 0) {
      setError("请至少提供一路材料：图片、视频、语音或文本陈述");
      return;
    }
    setError("");
    setNotes([]);
    setProgress([]);
    setSources([]);
    setTable(null);
    setDegraded(false);
    setRunning(true);
    eventsRef.current = [];
    setSavedRunId(null);
    setReplayError("");

    const fd = new FormData();
    const meta: Array<{ label: string; kind: string; timepoint: number | null }> = [];
    images.forEach((img) => {
      fd.append("files", img.file, img.file.name);
      meta.push({ label: img.file.name, kind: "image", timepoint: null });
    });
    frames.forEach((f) => {
      fd.append("files", f.blob, `frame-${f.timepoint}.jpg`);
      meta.push({ label: `第 ${f.timepoint} 秒画面`, kind: "frame", timepoint: f.timepoint });
    });
    fd.append("meta", JSON.stringify(meta));

    const transcripts = audioText.trim()
      ? [{ label: "语音转写", kind: "audio", text: audioText.trim(), timepoint: null }]
      : [];
    fd.append("transcripts", JSON.stringify(transcripts));
    fd.append("statement", statement);

    const ctrl = new AbortController();
    abortRef.current = ctrl;
    try {
      await streamFuse(fd, (ev) => {
        // 原样留存事件流，供「保存并回放」（后端落库前会洗掉原话与识别文本）
        eventsRef.current.push(ev as unknown as Record<string, unknown>);
        switch (ev.event) {
          case "start":
            setNotes((n) => [...n, `共 ${ev.total} 路材料，开始逐路处理`]);
            break;
          case "source_start":
            upsert({
              index: ev.index,
              label: ev.label,
              kind: ev.kind,
              status: "running",
              detail: "识别中…",
            });
            break;
          case "source_retry":
            upsert({
              index: ev.index,
              label: ev.label,
              kind: "",
              status: "retry",
              detail: "这一次没成功，正在重试…",
            });
            break;
          case "source_done":
            upsert({
              index: ev.index,
              label: ev.label,
              kind: "",
              status: "done",
              detail: `识别 ${ev.chars} 字，抽到 ${ev.slots.length} 项事实（${ev.ms}ms）`,
            });
            break;
          case "source_error":
            upsert({
              index: ev.index,
              label: ev.label,
              kind: "",
              status: "error",
              detail: ev.message,
            });
            break;
          case "dedupe":
            setNotes((n) => [
              ...n,
              `视频帧文本重复，已合并 ${ev.dropped.length} 帧（保留先出现的一帧）`,
            ]);
            break;
          case "facts":
            setTable(ev.table);
            setSources(ev.table.sources);
            break;
          case "done":
            setElapsed(ev.ms);
            setDegraded(ev.degraded);
            break;
          case "error":
            setError(ev.message);
            break;
          default:
            break;
        }
      }, ctrl.signal);
    } catch (e) {
      if (!ctrl.signal.aborted) setError(errMessage(e));
    } finally {
      setRunning(false);
      abortRef.current = null;
    }
  }

  async function decide(slot: string, sourceId: string) {
    if (!table) return;
    setDeciding(slot);
    try {
      const res = await resolveFuse(table, { [slot]: sourceId });
      setTable(res.table);
      setNotes((n) => [...n, `已确认「${slot}」，写回事实表`]);
    } catch (e) {
      setError(errMessage(e));
    } finally {
      setDeciding(null);
    }
  }

  /**
   * 保存本次核对的事件流并打开回放面板。
   * 回放只重播已落库的事件，不重跑模型；落库前后端会洗掉原话与识别文本
   * （src/replay_store.py），所以回放里只有过程与事实表结论，没有材料原文。
   */
  async function saveAndReplay() {
    if (eventsRef.current.length === 0) return;
    setSavingReplay(true);
    setReplayError("");
    try {
      const res = await saveReplay(
        "fuse",
        table
          ? `多源核对 · ${table.summary.sources} 路 · ${table.summary.slots} 项事实`
          : "一次多源核对",
        eventsRef.current,
        table
          ? {
              sources: table.summary.sources,
              slots: table.summary.slots,
              agreed: table.summary.agreed,
              conflicts: table.summary.conflicts,
              open_conflicts: table.open_conflicts ?? table.summary.conflicts,
              dropped: table.summary.dropped,
              degraded,
              elapsed_ms: elapsed,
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

  function addImages(files: FileList | null) {
    if (!files) return;
    const next = Array.from(files).slice(0, 4).map((file) => ({
      id: `${file.name}-${file.size}-${Math.random().toString(36).slice(2, 7)}`,
      file,
      preview: URL.createObjectURL(file),
    }));
    setImages((prev) => [...prev, ...next].slice(0, 4));
  }

  function reset() {
    images.forEach((i) => URL.revokeObjectURL(i.preview));
    frames.forEach((f) => URL.revokeObjectURL(f.preview));
    setImages([]);
    setFrames([]);
    setAudioText("");
    setStatement("");
    setProgress([]);
    setSources([]);
    setTable(null);
    setNotes([]);
    setError("");
    setDegraded(false);
    setElapsed(0);
    eventsRef.current = [];
    setSavedRunId(null);
    setReplayError("");
  }

  return (
    <main className="mx-auto max-w-[1200px] px-4 py-8 sm:px-6 lg:py-10">
      <header className="mb-6">
        <h1 className="text-xl font-semibold tracking-tight text-slate-900 sm:text-2xl">
          多源事实核对
        </h1>
        <p className="mt-1 max-w-3xl text-sm leading-relaxed text-slate-600">
          同一案件的照片、视频画面、录音与文字陈述一起提交，先各自抽成事实，
          再并到同一张表里交叉核对。同一项出现两个不同值时不会替你选，
          而是把两边的原话摆出来，等你确认后才写回。
        </p>
        <p className="mt-1 max-w-3xl text-sm leading-relaxed text-slate-600">
          本页只做多来源材料交叉核对；单份合同的逐条风险审查请去{" "}
          <Link href="/review" className="font-medium text-brand hover:underline">
            合同审查
          </Link>
          。
        </p>
      </header>

      <div className="grid gap-5 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
        {/* 左：材料输入 */}
        <section className="space-y-3">
          <div className="rounded-xl border border-slate-200 bg-white p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-sm font-medium text-slate-700">图片证据</div>
              <label className="cursor-pointer rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-700 hover:border-worker hover:text-worker">
                选择图片（最多 4 张）
                <input
                  type="file"
                  accept="image/*"
                  multiple
                  className="sr-only"
                  data-testid="fuse-image-input"
                  disabled={running}
                  onChange={(e) => {
                    addImages(e.target.files);
                    e.target.value = "";
                  }}
                />
              </label>
            </div>
            {images.length > 0 ? (
              <ul className="mt-3 flex flex-wrap gap-2">
                {images.map((img) => (
                  <li key={img.id} className="w-24">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={img.preview}
                      alt={img.file.name}
                      className="h-16 w-24 rounded-md border border-slate-200 object-cover"
                    />
                    <button
                      type="button"
                      onClick={() => {
                        URL.revokeObjectURL(img.preview);
                        setImages((prev) => prev.filter((p) => p.id !== img.id));
                      }}
                      className="mt-1 w-full truncate text-[11px] text-slate-500 hover:text-worker"
                      title={`移除 ${img.file.name}`}
                    >
                      移除 {img.file.name}
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-2 text-[11px] leading-snug text-slate-500">
                合同页、工资条、考勤表、解除通知都可以，单路最多 4 张。
              </p>
            )}
          </div>

          <VideoPicker frames={frames} onFrames={setFrames} disabled={running} />

          <div className="rounded-xl border border-slate-200 bg-white p-3">
            <div className="flex items-center justify-between gap-2">
              <div className="text-sm font-medium text-slate-700">语音补充</div>
              <VoiceInput onText={setAudioText} disabled={running} />
            </div>
            <textarea
              value={audioText}
              onChange={(e) => setAudioText(e.target.value)}
              rows={3}
              placeholder="点麦克风说出关键事实（如「我月薪 8000，2023 年 5 月入职」），识别后可在这里核对修改"
              className="mt-2 w-full resize-y rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-800 outline-none placeholder:text-slate-500 focus:border-worker"
            />
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-3">
            <label htmlFor="fuse-statement" className="text-sm font-medium text-slate-700">
              文本陈述
            </label>
            <textarea
              id="fuse-statement"
              value={statement}
              onChange={(e) => setStatement(e.target.value)}
              rows={3}
              placeholder="也可以直接写明关键事实，例如：我 2022 年 3 月 1 日入职，月薪 8000 元，2024 年 6 月被辞退"
              className="mt-2 w-full resize-y rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-800 outline-none placeholder:text-slate-500 focus:border-worker"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void submit()}
              disabled={running || total === 0}
              data-testid="fuse-submit"
              className="rounded-lg bg-worker px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50"
            >
              {running ? "核对中…" : `开始核对（${total} 路）`}
            </button>
            {running && (
              <button
                type="button"
                onClick={() => abortRef.current?.abort()}
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-600 hover:border-worker hover:text-worker"
              >
                停止
              </button>
            )}
            <button
              type="button"
              onClick={reset}
              disabled={running}
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-600 hover:border-worker hover:text-worker disabled:opacity-50"
            >
              清空
            </button>
            {table && (
              <button
                type="button"
                data-testid="save-replay"
                onClick={() => void saveAndReplay()}
                disabled={savingReplay || running}
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-600 hover:border-worker hover:text-worker disabled:opacity-50"
              >
                {savingReplay ? "保存中…" : "保存并回放"}
              </button>
            )}
          </div>

          {error && (
            <p className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
              {error}
            </p>
          )}
          {replayError && (
            <p className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
              {replayError}
            </p>
          )}
        </section>

        {/* 右：进度 + 事实表 */}
        <section className="space-y-4">
          {(progress.length > 0 || notes.length > 0) && (
            <div
              className="rounded-xl border border-slate-200 bg-white p-3"
              data-testid="fuse-progress"
            >
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-medium text-slate-800">逐路进度</h2>
                {elapsed > 0 && (
                  <span className="text-[11px] text-slate-500">总耗时 {elapsed}ms</span>
                )}
              </div>
              <ul className="mt-2 space-y-1.5">
                {progress.map((p) => (
                  <li key={p.index} className="flex items-start gap-2 text-xs">
                    <span
                      className={`mt-1 h-1.5 w-1.5 shrink-0 rounded-full ${
                        p.status === "done"
                          ? "bg-emerald-500"
                          : p.status === "error"
                            ? "bg-red-500"
                            : p.status === "retry"
                              ? "bg-amber-500"
                              : "animate-pulse bg-sky-500"
                      }`}
                    />
                    <span className="min-w-0">
                      <span className="font-medium text-slate-800">
                        {KIND_TEXT[p.kind] ?? p.kind ?? ""} {p.label}
                      </span>
                      <span className="ml-1 text-slate-600">{p.detail}</span>
                    </span>
                  </li>
                ))}
              </ul>
              {notes.length > 0 && (
                <ul className="mt-2 space-y-0.5 border-t border-slate-100 pt-2 text-[11px] text-slate-500">
                  {notes.map((n) => (
                    <li key={n}>· {n}</li>
                  ))}
                </ul>
              )}
              {degraded && (
                <p className="mt-2 rounded-lg bg-amber-50 px-2 py-1 text-[11px] text-amber-800">
                  有来源处理失败或未识别到文字，已跳过；下方事实表只基于成功的来源。
                </p>
              )}
            </div>
          )}

          {table && (
            <EvidenceBar
              className="mb-2"
              durationMs={elapsed || null}
              degraded={degraded}
              degradedLabel="有来源失败或未识别到文字"
              extra={[
                { key: "sources", label: "来源", value: `${table.summary.sources}`, tone: "muted" },
                { key: "slots", label: "槽位", value: `${table.summary.slots}`, tone: "muted" },
                {
                  key: "agreed",
                  label: "多源一致",
                  value: `${table.summary.agreed}`,
                  tone: table.summary.agreed > 0 ? "ok" : "muted",
                },
                {
                  key: "conflicts",
                  label: "待确认冲突",
                  value: `${table.open_conflicts ?? table.summary.conflicts}`,
                  tone: (table.open_conflicts ?? table.summary.conflicts) > 0 ? "warn" : "ok",
                },
                ...(table.summary.dropped > 0
                  ? [
                      {
                        key: "dropped",
                        label: "合并重复帧",
                        value: `${table.summary.dropped}`,
                        tone: "muted" as const,
                      },
                    ]
                  : []),
              ]}
            />
          )}

          {sources.length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-white p-3">
              <h2 className="text-sm font-medium text-slate-800">本次来源</h2>
              <ul className="mt-2 flex flex-wrap gap-1.5">
                {sources.map((s) => (
                  <li
                    key={s.id}
                    className={`rounded-md border px-2 py-0.5 text-[11px] ${
                      s.ok
                        ? "border-slate-200 bg-slate-50 text-slate-700"
                        : "border-slate-200 bg-white text-slate-500 line-through"
                    }`}
                    title={s.dropped ? "与前一帧内容重复，已合并" : undefined}
                  >
                    {s.kind_label} · {s.label}
                    {s.ok ? ` · ${s.chars} 字` : " · 已跳过"}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {table ? (
            <div className="rounded-xl border border-slate-200 bg-white p-3" data-testid="fuse-table">
              <FactTablePanel table={table} onDecide={(s, id) => void decide(s, id)} deciding={deciding} />
            </div>
          ) : (
            <div className="rounded-xl border border-dashed border-slate-300 bg-white/60 p-8 text-center text-sm text-slate-500">
              提交材料后，这里会显示「事实表 + 来源标注 + 冲突提示」。
            </div>
          )}
        </section>
      </div>

      {/* 分析回放：只重播已保存的事件，不重新调用模型 */}
      <ReplayPanel
        open={replayOpen}
        onClose={() => setReplayOpen(false)}
        initialRunId={savedRunId}
      />
    </main>
  );
}
