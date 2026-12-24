"use client";

import { useState, type ReactNode } from "react";

import { errMessage, fetchSearchViz, type SearchViz, type SearchVizCase, type SearchVizHit } from "@/lib/api";

/**
 * 检索剖析页：把一次生产检索的中间态摊开给用户看。
 *
 * 展示四件事，都对应一个真实疑问：
 *   「问题被改写成了什么」 —— 口语（没签合同能要双倍吗）到检索词（未订立书面劳动合同）的落差
 *   「这条是第几层召回的」 —— 混合 RRF 名次 / BM25 名次 / 仅向量，能看出重排前后的变化
 *   「为什么它排第一」     —— 重排得分与高亮位置，不用相信「AI 觉得相关」
 *   「有没有同类案子」     —— 类案来自独立索引（src/case_index.py），原文照录且给出可回溯 URL
 *
 * 不改检索：后端 /api/search/viz 只读调用现有函数（见 api/search_viz.py）。
 */

const SAMPLES = [
  "没签劳动合同能要二倍工资吗",
  "被辞退时公司不给补偿怎么办",
  "试用期最长可以约定多久",
  "外卖骑手和平台算劳动关系吗",
];

function spansOf(text: string, terms: string[]): Array<[number, number]> {
  const raw: Array<[number, number]> = [];
  terms.forEach((t) => {
    if (!t) return;
    let start = 0;
    for (;;) {
      const i = text.indexOf(t, start);
      if (i < 0) break;
      raw.push([i, i + t.length]);
      start = i + t.length;
    }
  });
  raw.sort((a, b) => a[0] - b[0]);
  const merged: Array<[number, number]> = [];
  raw.forEach(([a, b]) => {
    const last = merged[merged.length - 1];
    if (last && a <= last[1]) last[1] = Math.max(last[1], b);
    else merged.push([a, b]);
  });
  return merged;
}

const LEVEL_STYLE: Record<string, string> = {
  指导案例: "bg-worker text-white",
  典型案例: "bg-sky-100 text-sky-800",
  地方口径: "bg-slate-100 text-slate-700",
};

function CaseCard({ item, rank }: { item: SearchVizCase; rank: number }) {
  const spans = spansOf(item.gist, item.matched);
  return (
    <article className="rounded-xl border border-slate-200 bg-white p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex flex-wrap items-center gap-1.5 text-sm font-medium text-slate-900">
          <span className="rounded bg-slate-900 px-1.5 py-0.5 text-[11px] text-white">#{rank}</span>
          <span
            className={`rounded px-1.5 py-0.5 text-[11px] ${LEVEL_STYLE[item.source_level] ?? "bg-slate-100 text-slate-700"}`}
          >
            {item.source_level}
          </span>
          {item.case_id_label && (
            <span className="text-[11px] font-normal text-slate-500">{item.case_id_label}</span>
          )}
          <span>{item.title}</span>
        </h3>
        <span className="text-[11px] text-slate-600">
          {item.degraded ? "关键词召回" : `相关度 ${item.score.toFixed(3)}`}
        </span>
      </div>

      {item.case_name && item.case_name !== item.title && (
        <p className="mt-1 text-[12px] text-slate-500">
          {item.case_name}
          {item.case_no ? ` · ${item.case_no}` : ""}
        </p>
      )}

      <p className="mt-2 text-[12px] text-slate-500">
        {item.gist_section || "裁判要旨"}（原文照录）
      </p>
      <p className="mt-1 whitespace-pre-wrap text-[13px] leading-relaxed text-slate-700">
        <Highlighted text={item.gist} spans={spans} />
      </p>

      {item.result && (
        <p className="mt-2 text-[12px] leading-relaxed text-slate-600">
          <span className="text-slate-500">处理结果：</span>
          {item.result}
        </p>
      )}

      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-500">
        <span>
          {item.publisher} · {item.batch}
          {item.year ? ` · ${item.year}` : ""}
        </span>
        <a
          href={item.source_url}
          target="_blank"
          rel="noreferrer"
          className="text-worker underline decoration-dotted underline-offset-2 hover:opacity-80"
        >
          查看原文
        </a>
      </div>
    </article>
  );
}

function Highlighted({ text, spans }: { text: string; spans: Array<[number, number]> }) {
  if (!spans.length) return <>{text}</>;
  const parts: ReactNode[] = [];
  let last = 0;
  spans.forEach(([a, b], i) => {
    if (a > last) parts.push(text.slice(last, a));
    parts.push(
      <mark key={i} className="rounded bg-amber-200/80 px-0.5 text-slate-900">
        {text.slice(a, b)}
      </mark>
    );
    last = b;
  });
  if (last < text.length) parts.push(text.slice(last));
  return <>{parts}</>;
}

function LayerBadges({ hit }: { hit: SearchVizHit }) {
  return (
    <span className="flex flex-wrap items-center gap-1">
      {hit.fused_rank !== null && (
        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-700">
          混合 RRF #{hit.fused_rank}
        </span>
      )}
      {hit.bm25_rank !== null ? (
        <span className="rounded bg-sky-50 px-1.5 py-0.5 text-[11px] text-sky-700">
          BM25 #{hit.bm25_rank}
        </span>
      ) : (
        <span className="rounded bg-white px-1.5 py-0.5 text-[11px] text-slate-600 ring-1 ring-slate-200">
          仅向量召回
        </span>
      )}
      {hit.via && (
        <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-[11px] text-emerald-700">
          {hit.via}
        </span>
      )}
    </span>
  );
}

export default function SearchPage() {
  const [question, setQuestion] = useState(SAMPLES[0]);
  const [data, setData] = useState<SearchViz | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function run() {
    if (!question.trim() || loading) return;
    setLoading(true);
    setError("");
    try {
      setData(await fetchSearchViz(question.trim()));
    } catch (e) {
      setError(errMessage(e));
      setData(null);
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="mx-auto max-w-[1100px] px-4 py-8 sm:px-6 lg:py-10">
      <header className="mb-5">
        <h1 className="text-xl font-semibold tracking-tight text-slate-900 sm:text-2xl">
          检索剖析
        </h1>
        <p className="mt-1 max-w-3xl text-sm leading-relaxed text-slate-600">
          一次检索里，问题被改写成什么、每条法条是被哪一层召回的、重排给了多少分。
          界面只读取检索中间结果，不改变检索行为。
        </p>
      </header>

      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor="sv-q" className="sr-only">
          检索问题
        </label>
        <input
          id="sv-q"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") void run();
          }}
          placeholder="输入一个劳动法问题"
          className="min-w-0 flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-800 outline-none placeholder:text-slate-500 focus:border-worker"
        />
        <button
          type="button"
          onClick={() => void run()}
          disabled={loading || !question.trim()}
          data-testid="sv-submit"
          className="rounded-lg bg-worker px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50"
        >
          {loading ? "检索中…" : "剖析这次检索"}
        </button>
      </div>

      <div className="mt-2 flex flex-wrap gap-1.5">
        {SAMPLES.map((s) => (
          <button
            key={s}
            type="button"
            onClick={() => setQuestion(s)}
            className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[11px] text-slate-600 hover:border-worker hover:text-worker"
          >
            {s}
          </button>
        ))}
      </div>

      {error && (
        <p className="mt-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          {error}
        </p>
      )}

      {data && (
        <div className="mt-6 space-y-5">
          <section className="rounded-xl border border-slate-200 bg-white p-4">
            <h2 className="text-sm font-medium text-slate-800">改写前后对照</h2>
            <dl className="mt-3 space-y-2 text-xs">
              <div className="flex gap-2">
                <dt className="w-20 shrink-0 text-slate-500">原始问题</dt>
                <dd className="text-slate-800">{data.query.original}</dd>
              </div>
              <div className="flex gap-2">
                <dt className="w-20 shrink-0 text-slate-500">口语扩展后</dt>
                <dd className="text-slate-800">{data.query.expanded}</dd>
              </div>
              <div className="flex gap-2">
                <dt className="w-20 shrink-0 text-slate-500">重排视角</dt>
                <dd className="text-slate-800">{data.query.rerank_view}</dd>
              </div>
              <div className="flex gap-2">
                <dt className="w-20 shrink-0 text-slate-500">模型改写</dt>
                <dd className="text-slate-800">
                  {data.query.rewrites.length > 0 ? (
                    data.query.rewrites.join(" ／ ")
                  ) : (
                    <span className="text-slate-500">
                      口语词典已覆盖（{data.terms.join("、")}），本可直接检索，不额外改写
                    </span>
                  )}
                </dd>
              </div>
              <div className="flex gap-2">
                <dt className="w-20 shrink-0 text-slate-500">意图拆分</dt>
                <dd className="text-slate-800">
                  {data.query.multi
                    ? `多争议点：${data.query.intents.join("、")} → 子查询 ${data.query.sub_queries.length} 条`
                    : "单争议点，按原问题整体检索"}
                </dd>
              </div>
            </dl>
          </section>

          <section className="space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-medium text-slate-800">
                命中条文（{data.hit_count}）—— 按重排后名次
              </h2>
              <span className="text-[11px] text-slate-500">黄色为与问题词重合的位置</span>
            </div>
            {data.hits.map((hit) => (
              <article
                key={`${hit.law_name}-${hit.article_no}`}
                className="rounded-xl border border-slate-200 bg-white p-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-medium text-slate-900">
                    <span className="mr-1.5 rounded bg-slate-900 px-1.5 py-0.5 text-[11px] text-white">
                      #{hit.rank}
                    </span>
                    《{hit.law_name}》{hit.article_no}
                  </h3>
                  <span className="text-[11px] text-slate-600">
                    重排得分 {hit.score === null ? "—" : hit.score.toFixed(3)}
                  </span>
                </div>
                <div className="mt-1.5">
                  <LayerBadges hit={hit} />
                </div>
                <p className="mt-2 whitespace-pre-wrap text-[13px] leading-relaxed text-slate-700">
                  <Highlighted text={hit.text} spans={hit.spans} />
                </p>
              </article>
            ))}
            {data.hits.length === 0 && (
              <p className="rounded-xl border border-dashed border-slate-300 px-3 py-6 text-center text-sm text-slate-600">
                没有检索到相关条文（分数都低于阈值），此时问答会走「依据不足」拒答。
              </p>
            )}
          </section>

          <section className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-medium text-slate-800">
                类案（{data.case_count}）—— 按来源等级加权后排序
              </h2>
              <span className="text-[11px] text-slate-500">
                标题/要旨/结果原文照录 · 可逐条打开核验
              </span>
            </div>
            {data.cases.map((item, i) => (
              <CaseCard key={item.id} item={item} rank={i + 1} />
            ))}
            {data.cases.length === 0 && (
              <p className="rounded-xl border border-dashed border-slate-300 px-3 py-6 text-center text-sm text-slate-600">
                语料库中没有相关度达到阈值的同类案例，本次不陈列类案（宁可不给，也不拿不相干的案子凑数）。
              </p>
            )}
          </section>
        </div>
      )}
    </main>
  );
}
