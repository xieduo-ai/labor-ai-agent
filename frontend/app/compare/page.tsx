"use client";

import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { errMessage, getApiBase, requestJson } from "@/lib/api";

interface CalcResult {
  amount: number;
  label: string;
  formula: string;
  note: string;
}

const CASES = [
  {
    key: "illegal",
    title: "无理由辞退",
    subtitle: "《劳动合同法》第 87 条 · 违法解除",
    accent: "text-red-600",
    bg: "from-red-50 to-white",
    border: "border-red-200",
    badge: "bg-red-100 text-red-700",
    detail: "公司没有任何法定理由，直接口头通知「明天不用来了」",
    scenario: "illegal",
    advance: false,
  },
  {
    key: "incompetent",
    title: "不能胜任工作",
    subtitle: "《劳动合同法》第 40 条 · 无过失性辞退",
    accent: "text-amber-600",
    bg: "from-amber-50 to-white",
    border: "border-amber-200",
    badge: "bg-amber-100 text-amber-700",
    detail: "绩效不达标，经培训/调岗仍不合格，公司未提前 30 天通知",
    scenario: "incompetent",
    advance: true,
  },
  {
    key: "serious_violation",
    title: "严重违纪",
    subtitle: "《劳动合同法》第 39 条 · 过失性辞退",
    accent: "text-emerald-600",
    bg: "from-emerald-50 to-white",
    border: "border-emerald-200",
    badge: "bg-emerald-100 text-emerald-700",
    detail: "考勤造假/泄露商业机密，公司依法解除，无需支付补偿",
    scenario: "serious_violation",
    advance: false,
  },
];

export default function ComparePage() {
  const [salary, setSalary] = useState(8000);
  const [years, setYears] = useState(3);

  // 服务端状态交给 TanStack Query：缓存、去重、loading/error 全部由它管，
  // 输入变化只是换 queryKey，不再用 useEffect 手动 fetch（避免级联渲染）。
  const {
    data: results,
    isPending: loading,
    error: queryError,
    refetch,
    isFetching,
  } = useQuery({
    queryKey: ["compare", salary, years],
    enabled: salary > 0 && years > 0,
    queryFn: async () => {
      const settled = await Promise.all(
        CASES.map(async (c) => {
          // 统一取数层：20 秒超时，网络异常/5xx/非 JSON 都转成人话（lib/api.ts）
          const data = await requestJson<CalcResult>(`${getApiBase()}/api/calc`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              monthly_wage: salary,
              work_years: years,
              scenario: c.scenario,
              advance_notice: c.advance,
            }),
          });
          return [c.key, data] as const;
        })
      );
      return Object.fromEntries(settled) as Record<string, CalcResult>;
    },
    staleTime: 60 * 1000,
    retry: 1,
  });
  const error = queryError ? errMessage(queryError) : "";

  return (
    <div className="mx-auto max-w-5xl px-4 py-10">
      <div className="text-center">
        <h1 className="text-2xl font-bold text-slate-900">⚖️ 同一件事，三种判法</h1>
        <p className="mt-2 text-sm text-slate-500">
          同一个员工，被同一个老板辞退，只因为「解除理由」不同，金额从 0 到数万元完全不同。
          <br />
          这就是为什么 AI 不能只给一个「大概数字」。
        </p>
      </div>

      {/* 输入区 */}
      <div className="mt-8 flex flex-wrap items-end justify-center gap-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div>
          <label className="text-xs font-medium text-slate-500">月薪（元）</label>
          <input
            type="number"
            value={salary}
            onChange={(e) => setSalary(Number(e.target.value))}
            className="mt-1 w-full sm:w-32 rounded-lg border border-slate-300 px-3 py-2 text-center text-lg font-bold"
          />
        </div>
        <div className="text-2xl text-slate-300 hidden sm:block">×</div>
        <div>
          <label className="text-xs font-medium text-slate-500">工龄（年）</label>
          <input
            type="number"
            step="0.5"
            value={years}
            onChange={(e) => setYears(Number(e.target.value))}
            className="mt-1 w-full sm:w-24 rounded-lg border border-slate-300 px-3 py-2 text-center text-lg font-bold"
          />
        </div>
        <div className="text-2xl text-slate-300 hidden sm:block">=</div>
        <div className="text-center sm:text-left">
          <div className="text-xs text-slate-400">三种解除理由，三种金额</div>
          <div className="text-lg font-medium text-slate-700">
            {loading ? "计算中…" : error ? "暂时取不到结果" : "见下方三卡"}
          </div>
          {error && (
            <div className="mt-1 flex items-center justify-center gap-2 sm:justify-start" data-testid="compare-error">
              <span className="text-[11px] text-red-600">{error}</span>
              <button
                type="button"
                onClick={() => void refetch()}
                disabled={isFetching}
                className="rounded border border-slate-300 px-2 py-0.5 text-[11px] text-slate-600 hover:bg-slate-50 disabled:opacity-50"
              >
                {isFetching ? "重试中…" : "重试"}
              </button>
            </div>
          )}
        </div>
      </div>

      {/* 三卡对照 */}
      <div className="mt-8 grid gap-4 md:grid-cols-3">
        {CASES.map((c) => {
          const r = results?.[c.key];
          return (
            <div
              key={c.key}
              className={`rounded-2xl border ${c.border} bg-gradient-to-b ${c.bg} p-5 shadow-sm transition-shadow hover:shadow-md`}
            >
              <div className="flex items-start justify-between">
                <div>
                  <div className={`text-[11px] font-medium ${c.badge} inline-block rounded px-2 py-0.5`}>
                    {c.scenario === "illegal" ? "2N" : c.scenario === "incompetent" ? "N+1" : "0 补偿"}
                  </div>
                  <h2 className={`mt-2 text-lg font-bold ${c.accent}`}>{c.title}</h2>
                  <div className="mt-0.5 text-[11px] text-slate-500">{c.subtitle}</div>
                </div>
              </div>

              <p className="mt-3 text-[12px] leading-relaxed text-slate-600">{c.detail}</p>

              <div className="mt-4 border-t border-slate-200 pt-3">
                <div className="text-[10px] text-slate-400">计算结果</div>
                {r ? (
                  <>
                    <div className={`mt-1 text-3xl font-bold ${c.accent}`}>
                      ¥ {r.amount.toLocaleString()}
                    </div>
                    <div className="mt-1 font-mono text-[10px] text-slate-500">{r.formula}</div>
                    <div className="mt-1 line-clamp-2 text-[10px] text-slate-400">{r.note}</div>
                  </>
                ) : (
                  <div className="mt-1 text-2xl font-bold text-slate-300">—</div>
                )}
              </div>

              {/* 深链：把这套事实原样带到计算器，进页面就预填并算一次，不用再手填一遍 */}
              <Link
                href={`/worker/calculator?wage=${salary}&years=${years}&scenario=${c.scenario}${
                  c.advance ? "&advance=1" : ""
                }`}
                data-testid={`compare-detail-${c.key}`}
                className="mt-3 inline-block text-[11px] font-medium text-brand hover:underline"
              >
                看这一种的计算过程 →
              </Link>
            </div>
          );
        })}
      </div>

      {/* 结论 */}
      <div className="mt-8 rounded-2xl border border-slate-200 bg-slate-50 p-6">
        <div className="text-sm font-semibold text-slate-700">为什么这个页面重要？</div>
        <ul className="mt-2 space-y-1.5 text-[12.5px] leading-relaxed text-slate-600">
          <li>· <strong>同一个员工</strong>，只因为解除理由从「违纪」变成「没理由」，金额从 0 跳到数万元。</li>
          <li>· 纯大模型只会猜一个数字，<strong>我们的确定性引擎会把三种口径全算出来让你选</strong>。</li>
          <li>· 这就是为什么答辩时要现场演示：输入工资年限，三张卡同时翻转。</li>
        </ul>
      </div>
    </div>
  );
}
