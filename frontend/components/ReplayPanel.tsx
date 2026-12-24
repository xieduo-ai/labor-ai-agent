"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { errMessage, fetchReplay, listReplays, type ReplayRun, type ReplayRunMeta } from "@/lib/api";

/**
 * 分析回放面板：把一次分析存下来的事件流按时间轴重播。
 *
 * 为什么不是「重新跑一遍」：重跑会调模型，结论可能与当时不同，评审看到的东西就不再是
 * 当事人当时看到的东西。回放只重播已落库的事件，因此「回放 = 当时过程」，可逐帧核对。
 *
 * 隐私：落库时已由后端洗掉原始合同文本（src/replay_store.py），面板只显示事件与结论。
 */

type Step = {
  key: string;
  kind: string;
  title: string;
  detail: string;
  tone: "info" | "tool" | "danger" | "ok";
};

const TONE: Record<Step["tone"], string> = {
  info: "border-slate-200 bg-slate-50 text-slate-700",
  tool: "border-sky-200 bg-sky-50 text-sky-900",
  danger: "border-amber-200 bg-amber-50 text-amber-900",
  ok: "border-emerald-200 bg-emerald-50 text-emerald-900",
};

function short(v: unknown, n = 120): string {
  const s = typeof v === "string" ? v : JSON.stringify(v ?? "");
  return s.length > n ? `${s.slice(0, n)}…` : s;
}

/** 把 SSE 事件序列压成可读步骤；连续 token 合并成一条「回答」，避免几百行碎字。 */
function toSteps(run: ReplayRun): Step[] {
  const steps: Step[] = [];
  let answer = "";
  let answerOpen = false;

  const flush = () => {
    if (!answer.trim()) return;
    steps.push({
      key: `answer-${steps.length}`,
      kind: "answer",
      title: "回答正文（逐字流合并）",
      detail: short(answer, 200),
      tone: "ok",
    });
    answer = "";
    answerOpen = false;
  };

  (run.events || []).forEach((ev, i) => {
    const name = String(ev.event || "");
    if (name === "token") {
      answer += String((ev as { text?: string }).text ?? "");
      answerOpen = true;
      return;
    }
    if (answerOpen) flush();

    if (name === "domain") {
      const inDomain = Boolean((ev as { in_domain?: boolean }).in_domain);
      const topic = String((ev as { topic?: string }).topic ?? "");
      steps.push({
        key: `e${i}`,
        kind: name,
        title: "领域前置判定",
        detail: inDomain ? "领域内，进入工具循环" : `领域外（${topic || "其他"}），短路不检索`,
        tone: inDomain ? "info" : "danger",
      });
    } else if (name === "facts") {
      const known = ((ev as { known?: string[] }).known ?? []).length;
      const missing = ((ev as { missing?: string[] }).missing ?? []).length;
      steps.push({
        key: `e${i}`,
        kind: name,
        title: "事实槽位",
        detail: `已确认 ${known} 项${missing ? `，缺 ${missing} 项` : ""}`,
        tone: "info",
      });
    } else if (name === "plan") {
      const plan = ev as { goal?: string; steps?: string[] };
      steps.push({
        key: `e${i}`,
        kind: name,
        title: "登记执行计划",
        detail: `${plan.goal ?? ""}（${(plan.steps ?? []).length} 步）`,
        tone: "info",
      });
    } else if (name === "step") {
      const s = ev as { kind?: string; label?: string; detail?: string; args?: unknown };
      steps.push({
        key: `e${i}`,
        kind: name,
        title: s.kind === "tool_call" ? `调用工具：${s.label ?? ""}` : `工具返回：${s.label ?? ""}`,
        detail: s.detail ? short(s.detail, 160) : short(s.args, 160),
        tone: "tool",
      });
    } else if (name === "repair") {
      steps.push({
        key: `e${i}`,
        kind: name,
        title: "输出前补跑",
        detail: short((ev as { reasons?: string[] }).reasons, 160),
        tone: "danger",
      });
    } else if (name === "done") {
      const d = ev as {
        tools_used?: string[];
        rounds?: number;
        citation_audit?: { verified?: number; total?: number; unverified?: string[] };
        guard_audit?: { hits?: number };
      };
      const c = d.citation_audit;
      const bits = [
        `工具 ${(d.tools_used ?? []).length} 个`,
        `轮次 ${d.rounds ?? 0}`,
        c && c.total ? `引用核验 ${c.verified ?? 0}/${c.total}` : "",
        d.guard_audit?.hits ? `安全闸改写 ${d.guard_audit.hits} 处` : "",
      ].filter(Boolean);
      steps.push({
        key: `e${i}`,
        kind: name,
        title: "本次分析完成",
        detail: bits.join(" · "),
        tone: "ok",
      });
    } else if (name === "error") {
      steps.push({
        key: `e${i}`,
        kind: name,
        title: "错误",
        detail: short((ev as { message?: string }).message, 160),
        tone: "danger",
      });
    } else {
      steps.push({ key: `e${i}`, kind: name, title: name, detail: "", tone: "info" });
    }
  });
  if (answerOpen) flush();
  return steps;
}

export function ReplayPanel({
  open,
  onClose,
  initialRunId,
}: {
  open: boolean;
  onClose: () => void;
  initialRunId?: string | null;
}) {
  const [runs, setRuns] = useState<ReplayRunMeta[]>([]);
  const [run, setRun] = useState<ReplayRun | null>(null);
  const [cursor, setCursor] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const listRef = useRef<HTMLDivElement | null>(null);

  const steps = useMemo(() => (run ? toSteps(run) : []), [run]);

  const loadRun = useCallback(async (id: string) => {
    setLoading(true);
    setError("");
    try {
      const data = await fetchReplay(id);
      setRun(data);
      setCursor(0);
      setPlaying(false);
    } catch (e) {
      setError(errMessage(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    void (async () => {
      try {
        const list = await listReplays(20);
        setRuns(list);
        if (initialRunId) await loadRun(initialRunId);
      } catch (e) {
        setError(errMessage(e));
      }
    })();
  }, [open, initialRunId, loadRun]);

  // 播放：按固定节拍前进，速度可调；到最后一步自动停
  useEffect(() => {
    if (!playing || steps.length === 0) return;
    const timer = window.setInterval(() => {
      setCursor((c) => {
        if (c + 1 >= steps.length) {
          setPlaying(false);
          return steps.length - 1;
        }
        return c + 1;
      });
    }, Math.max(180, 900 / speed));
    return () => window.clearInterval(timer);
  }, [playing, speed, steps.length]);

  // 当前步骤滚动到可视区
  useEffect(() => {
    const el = listRef.current?.querySelector<HTMLElement>(`[data-step="${cursor}"]`);
    el?.scrollIntoView({ block: "nearest" });
  }, [cursor]);

  if (!open) return null;

  const progress = steps.length ? Math.round(((cursor + 1) / steps.length) * 100) : 0;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-3">
      <div
        data-testid="replay-panel"
        className="flex max-h-[86vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl bg-white shadow-xl"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-semibold text-slate-900">分析回放</h2>
            <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] text-amber-800">
              回放模式，非实时
            </span>
            {run && (
              <span className="text-[11px] text-slate-500">
                {run.label || run.kind} · {run.created_at} · {run.events.length} 个事件
              </span>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-200 px-2.5 py-1 text-[12px] text-slate-600 hover:bg-slate-50"
          >
            关闭
          </button>
        </div>

        {error && (
          <p className="mx-4 mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-[12px] text-red-700">
            {error}
          </p>
        )}

        <div className="grid min-h-0 flex-1 grid-cols-1 gap-0 sm:grid-cols-[220px,1fr]">
          {/* 已保存的分析列表 */}
          <div className="max-h-40 overflow-y-auto border-b border-slate-100 p-2 sm:max-h-none sm:border-b-0 sm:border-r">
            <div className="px-1 pb-1 text-[11px] font-medium text-slate-500">已保存的分析</div>
            {runs.length === 0 && (
              <p className="px-1 py-2 text-[11px] text-slate-400">
                还没有保存过分析。在助手页完成一次回答后点「保存并回放」。
              </p>
            )}
            {runs.map((r) => (
              <button
                key={r.id}
                type="button"
                data-testid="replay-run-item"
                onClick={() => void loadRun(r.id)}
                className={`mb-1 block w-full rounded-lg px-2 py-1.5 text-left text-[11px] leading-4 ${
                  run?.id === r.id
                    ? "bg-worker/10 text-worker"
                    : "text-slate-600 hover:bg-slate-50"
                }`}
              >
                <div className="truncate font-medium">{r.label || r.kind}</div>
                <div className="text-[10px] text-slate-400">
                  {r.created_at} · {r.event_count} 事件
                </div>
              </button>
            ))}
          </div>

          {/* 时间轴 */}
          <div className="flex min-h-0 flex-col">
            <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 px-3 py-2">
              <button
                type="button"
                data-testid="replay-play"
                onClick={() => {
                  if (!run) return;
                  if (cursor + 1 >= steps.length) setCursor(0);
                  setPlaying((p) => !p);
                }}
                disabled={!run || steps.length === 0}
                className="rounded-lg bg-worker px-3 py-1 text-[12px] font-medium text-white disabled:opacity-40"
              >
                {playing ? "暂停" : "播放"}
              </button>
              <button
                type="button"
                onClick={() => {
                  setPlaying(false);
                  setCursor((c) => Math.min(c + 1, Math.max(0, steps.length - 1)));
                }}
                disabled={!run || cursor + 1 >= steps.length}
                className="rounded-lg border border-slate-200 px-2.5 py-1 text-[12px] text-slate-600 disabled:opacity-40"
              >
                快进一步
              </button>
              <select
                aria-label="回放速度"
                value={speed}
                onChange={(e) => setSpeed(Number(e.target.value))}
                className="rounded-lg border border-slate-200 px-1.5 py-1 text-[12px] text-slate-600"
              >
                <option value={1}>1×</option>
                <option value={2}>2×</option>
                <option value={4}>4×</option>
              </select>
              <span className="text-[11px] text-slate-500">
                {steps.length ? `${Math.min(cursor + 1, steps.length)}/${steps.length}` : "—"} · {progress}%
              </span>
            </div>

            <div className="h-1 w-full bg-slate-100">
              <div className="h-1 bg-worker transition-all" style={{ width: `${progress}%` }} />
            </div>

            <div ref={listRef} className="min-h-0 flex-1 overflow-y-auto p-3">
              {!run && !loading && (
                <p className="py-10 text-center text-[12px] text-slate-400">
                  选择左侧一次分析，或先在助手页保存本次分析。
                </p>
              )}
              {loading && <p className="py-10 text-center text-[12px] text-slate-400">读取中…</p>}
              <ol className="space-y-1.5">
                {steps.map((s, i) => (
                  <li
                    key={s.key}
                    data-step={i}
                    data-testid={i === cursor ? "replay-current" : undefined}
                    className={`rounded-lg border px-2.5 py-1.5 text-[12px] transition-opacity ${
                      TONE[s.tone]
                    } ${i > cursor ? "opacity-35" : ""} ${
                      i === cursor ? "ring-2 ring-worker/40" : ""
                    }`}
                  >
                    <div className="font-medium">{s.title}</div>
                    {s.detail && <div className="mt-0.5 text-[11px] opacity-80">{s.detail}</div>}
                  </li>
                ))}
              </ol>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
