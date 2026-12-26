"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { errMessage, getApiBase, requestJson } from "@/lib/api";

type Scenario = string;

interface CalcResult {
  n_months: number;
  multiplier: number;
  extra_months: number;
  monthly_wage: number;
  amount: number;
  label: string;
  formula: string;
  note: string;
  capped: boolean;
  breakdown: { label: string; value: string; law: string }[];
}

interface Scn {
  v: Scenario;
  label: string;
  /** 是否需要工作年限输入 */
  needYears?: boolean;
  /** 是否需要「未提前30天通知」代通知金开关 */
  advance?: boolean;
  /** 专项类额外输入：未签月数 / 未休天数 / 三种加班小时 / 伤残等级 */
  special?: "unsigned_months" | "leave_days" | "overtime" | "grade";
}

const GROUPS: { group: string; items: Scn[] }[] = [
  {
    group: "解除 / 终止类（走 N / 2N / +1 引擎）",
    items: [
      { v: "illegal", label: "违法解除 / 终止（无理由、末位淘汰、孕期辞退等）", needYears: true },
      { v: "maternity", label: "女职工孕期 / 产期 / 哺乳期被违法解除", needYears: true },
      { v: "negotiate", label: "协商一致解除（单位提出）", needYears: true },
      { v: "layoff", label: "经济性裁员", needYears: true },
      { v: "incompetent", label: "不能胜任工作，经培训 / 调岗仍不能胜任", needYears: true, advance: true },
      { v: "objective", label: "客观情况重大变化，合同无法履行", needYears: true, advance: true },
      { v: "probation_fail", label: "试用期不符合录用条件，单位依法解除（无补偿）", needYears: true },
      { v: "serious_violation", label: "严重违纪 / 严重失职，单位依法解除（无补偿）", needYears: true },
    ],
  },
  {
    group: "专项索赔类（独立计算口径）",
    items: [
      { v: "double_wage", label: "未签书面劳动合同二倍工资", special: "unsigned_months" },
      { v: "annual_leave", label: "应休未休年休假工资折算", special: "leave_days" },
      { v: "overtime", label: "加班费追索（延时 / 休息日 / 法定节假日）", special: "overtime" },
      { v: "work_injury", label: "工伤一次性伤残补助金（需伤残等级）", special: "grade" },
    ],
  },
];

const ALL: Scn[] = GROUPS.flatMap((g) => g.items);
const byV = (v: Scenario) => ALL.find((s) => s.v === v)!;

/**
 * 把接口响应归一成页面能安全渲染的形状。
 * 明细（breakdown）、备注、公式都是可选字段：旧版本后端或网关截断时可能没有，
 * 直接 result.breakdown.map 会让整页崩到错误边界，所以缺失一律补默认值再降级展示。
 */
function normalizeResult(raw: Partial<CalcResult> | null | undefined): CalcResult {
  const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : NaN);
  const str = (v: unknown, fallback = "") => (typeof v === "string" ? v : fallback);
  const breakdown = Array.isArray(raw?.breakdown)
    ? raw.breakdown
        .filter((b) => b && typeof b === "object")
        .map((b) => {
          const row = b as { label?: unknown; value?: unknown; law?: unknown };
          return {
            label: str(row.label, "—"),
            value: str(row.value, "—"),
            law: str(row.law),
          };
        })
    : [];
  return {
    n_months: num(raw?.n_months),
    multiplier: num(raw?.multiplier),
    extra_months: num(raw?.extra_months),
    monthly_wage: num(raw?.monthly_wage),
    amount: num(raw?.amount),
    label: str(raw?.label, "计算结果"),
    formula: str(raw?.formula),
    note: str(raw?.note),
    capped: Boolean(raw?.capped),
    breakdown,
  };
}

export default function Calculator() {
  const [salary, setSalary] = useState("");
  const [years, setYears] = useState("");
  const [reason, setReason] = useState<Scenario>("illegal");
  const [advance, setAdvance] = useState(false);
  const [unsignedMonths, setUnsignedMonths] = useState("");
  const [leaveDays, setLeaveDays] = useState("");
  const [hrsNormal, setHrsNormal] = useState("");
  const [hrsRest, setHrsRest] = useState("");
  const [hrsLegal, setHrsLegal] = useState("");
  const [grade, setGrade] = useState("10");
  // 当地社平工资可选：填了才按三倍封顶，不填按实发工资算并提示
  const [avgWage, setAvgWage] = useState("");
  const [result, setResult] = useState<CalcResult | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  // 由 /compare 的结论卡带参数跳进来时置 true，页面上给一句「这是从对照页带过来的」
  const [fromCompare, setFromCompare] = useState(false);

  const cur = useMemo(() => byV(reason), [reason]);

  /**
   * 真正发请求的地方：把「用哪套数值」显式传进来。
   * 手填与深链共用同一条路径，避免出现两套算法口径。
   */
  async function postCalc(v: { wage: number; years: number; reason: Scenario; advance: boolean }) {
    const scn = byV(v.reason);
    setError("");
    setLoading(true);
    try {
      const data = await requestJson<CalcResult>(`${getApiBase()}/api/calc`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          monthly_wage: v.wage,
          work_years: scn.needYears ? v.years : 0,
          scenario: v.reason,
          local_avg_wage: avgWage ? parseFloat(avgWage) : null,
          advance_notice: scn.advance ? v.advance : false,
          unsigned_months: unsignedMonths ? parseFloat(unsignedMonths) : 11,
          leave_days: leaveDays ? parseFloat(leaveDays) : 0,
          hrs_normal: hrsNormal ? parseFloat(hrsNormal) : 0,
          hrs_rest: hrsRest ? parseFloat(hrsRest) : 0,
          hrs_legal: hrsLegal ? parseFloat(hrsLegal) : 0,
          injury_grade: grade ? parseInt(grade, 10) : 10,
        }),
      });
      // 字段缺失在这里补齐，渲染层只处理归一后的结果
      setResult(normalizeResult(data));
    } catch (e) {
      setError(errMessage(e));
    } finally {
      setLoading(false);
    }
  }

  async function calc() {
    const s = parseFloat(salary);
    if (!s) {
      setError("请填写月薪");
      return;
    }
    const y = parseFloat(years);
    if (cur.needYears && Number.isNaN(y)) {
      setError("解除 / 终止类请填写工作年限");
      return;
    }
    await postCalc({
      wage: s,
      years: cur.needYears ? y : 0,
      reason,
      advance: cur.advance ? advance : false,
    });
  }

  /**
   * 深链：/compare 的三张结论卡带 ?wage=&years=&scenario=[&advance=1] 跳过来，
   * 进页面即预填并算一次，评委不用把同一组数字再手填一遍。
   * 只在首次进入读一次地址栏；之后手改输入不会被参数覆盖，无参数的用法完全不变。
   *
   * 为什么放在 setTimeout 里：地址栏只有浏览器才有（静态导出的预渲染阶段没有），
   * 而且水合完成后再改状态才不会前后不一致；React Compiler 的 lint 也不允许
   * 在 effect 里同步 setState（会触发级联渲染）。
   */
  useEffect(() => {
    const timer = window.setTimeout(() => {
      const q = new URLSearchParams(window.location.search);
      const wage = Number(q.get("wage"));
      const target = ALL.find((s) => s.v === q.get("scenario"));
      if (!Number.isFinite(wage) || wage <= 0 || !target) return;
      const yearsParam = Number(q.get("years"));
      const yearsValue = Number.isFinite(yearsParam) && yearsParam > 0 ? yearsParam : 0;
      const adv = q.get("advance") === "1" || q.get("advance") === "true";
      setSalary(String(wage));
      setYears(yearsValue ? String(yearsValue) : "");
      setReason(target.v);
      setAdvance(target.advance ? adv : false);
      setFromCompare(true);
      void postCalc({ wage, years: yearsValue, reason: target.v, advance: target.advance ? adv : false });
    }, 0);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="mx-auto max-w-2xl px-4 py-10">
      <h1 className="text-2xl font-bold text-slate-900">🧮 赔偿金计算器</h1>
      <p className="mt-1 text-sm text-slate-500">
        覆盖 11 类高频解除 / 终止与专项索赔情形。规则依据《劳动合同法》第 40、46、47、82、87 条等，
        由确定性引擎计算，不靠模型心算。
      </p>

      {/* 深链解释条：从三结论对照页带参数进来时才有，说明数字是带过来的，不是自己算的 */}
      {fromCompare && (
        <div
          className="mt-3 flex flex-wrap items-center gap-2 rounded-xl border border-brand/30 bg-brand/5 px-3 py-2 text-[12px] text-slate-700"
          data-testid="calc-from-compare"
        >
          <span>
            已按「三结论对照」页带入的事实预填并算好：月薪 {salary} 元 / 工龄 {years || 0} 年。改数字后点「计算」即可重算。
          </span>
          <Link href="/compare" className="font-medium text-brand hover:underline">
            回对照页
          </Link>
        </div>
      )}

      <div className="mt-8 space-y-4 rounded-2xl bg-white p-6 shadow-sm">
        {/* 情形选择：分组单选 */}
        <div>
          <label className="text-sm font-medium text-slate-700">解除 / 索赔情形</label>
          <div className="mt-2 space-y-3">
            {GROUPS.map((g) => (
              <div key={g.group}>
                <div className="mb-1 text-[11px] font-medium uppercase tracking-wide text-slate-400">
                  {g.group}
                </div>
                <div className="grid gap-1.5 sm:grid-cols-2">
                  {g.items.map((it) => (
                    <label
                      key={it.v}
                      className={`flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-[12.5px] transition-colors ${
                        reason === it.v
                          ? "border-brand bg-brand/5 text-slate-900"
                          : "border-slate-200 text-slate-600 hover:border-slate-300"
                      }`}
                    >
                      <input
                        type="radio"
                        name="reason"
                        checked={reason === it.v}
                        onChange={() => setReason(it.v)}
                        className="accent-brand"
                      />
                      {it.label}
                    </label>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* 动态输入 */}
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className="text-sm font-medium text-slate-700">
              本人工资 / 月薪（元）
            </label>
            <input
              type="number"
              value={salary}
              onChange={(e) => setSalary(e.target.value)}
              placeholder="例如 8000"
              className="mt-1 w-full rounded-lg border border-slate-300 px-4 py-2"
            />
          </div>

          {cur.needYears && (
            <div>
              <label className="text-sm font-medium text-slate-700">
                工作年限（年，可小数如 3.5）
              </label>
              <input
                type="number"
                step="0.5"
                value={years}
                onChange={(e) => setYears(e.target.value)}
                placeholder="例如 3.5"
                className="mt-1 w-full rounded-lg border border-slate-300 px-4 py-2"
              />
            </div>
          )}

          {cur.special === "unsigned_months" && (
            <div>
              <label className="text-sm font-medium text-slate-700">未签合同月数（封顶 11）</label>
              <input
                type="number"
                value={unsignedMonths}
                onChange={(e) => setUnsignedMonths(e.target.value)}
                placeholder="例如 5"
                className="mt-1 w-full rounded-lg border border-slate-300 px-4 py-2"
              />
            </div>
          )}

          {cur.special === "leave_days" && (
            <div>
              <label className="text-sm font-medium text-slate-700">未休年假天数</label>
              <input
                type="number"
                value={leaveDays}
                onChange={(e) => setLeaveDays(e.target.value)}
                placeholder="例如 10"
                className="mt-1 w-full rounded-lg border border-slate-300 px-4 py-2"
              />
            </div>
          )}

          {cur.special === "overtime" && (
            <>
              <div>
                <label className="text-sm font-medium text-slate-700">延时加班（小时 / 月）</label>
                <input type="number" value={hrsNormal} onChange={(e) => setHrsNormal(e.target.value)} placeholder="例如 20" className="mt-1 w-full rounded-lg border border-slate-300 px-4 py-2" />
              </div>
              <div>
                <label className="text-sm font-medium text-slate-700">休息日加班（小时 / 月）</label>
                <input type="number" value={hrsRest} onChange={(e) => setHrsRest(e.target.value)} placeholder="例如 16" className="mt-1 w-full rounded-lg border border-slate-300 px-4 py-2" />
              </div>
              <div>
                <label className="text-sm font-medium text-slate-700">法定节假日加班（小时 / 月）</label>
                <input type="number" value={hrsLegal} onChange={(e) => setHrsLegal(e.target.value)} placeholder="例如 3" className="mt-1 w-full rounded-lg border border-slate-300 px-4 py-2" />
              </div>
            </>
          )}

          {cur.special === "grade" && (
            <div>
              <label className="text-sm font-medium text-slate-700">伤残等级（1~10 级）</label>
              <select value={grade} onChange={(e) => setGrade(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-4 py-2">
                {Array.from({ length: 10 }, (_, i) => 10 - i).map((g) => (
                  <option key={g} value={g}>{g} 级（补助金 {[27,25,23,21,18,16,13,11,9,7][g-1]} 个月本人工资）</option>
                ))}
              </select>
            </div>
          )}
        </div>

        {cur.advance && (
          <label className="flex items-center gap-2 text-[13px] text-slate-600">
            <input type="checkbox" checked={advance} onChange={(e) => setAdvance(e.target.checked)} className="accent-brand" />
            单位未提前 30 日书面通知（加付 1 个月代通知金，即 N+1）
          </label>
        )}

        <details className="rounded-lg bg-slate-50 p-3">
          <summary className="cursor-pointer text-sm text-slate-600">
            高薪人群可选：当地上年度职工月平均工资
          </summary>
          <input
            type="number"
            value={avgWage}
            onChange={(e) => setAvgWage(e.target.value)}
            placeholder="例如 10000（用于三倍封顶校验）"
            className="mt-2 w-full rounded-lg border border-slate-300 px-4 py-2 text-sm"
          />
          <p className="mt-1 text-xs text-slate-400">
            月薪高于社平三倍时按三倍计，且年限最高按 12 年算（第 47 条第 2 款）。
          </p>
        </details>

        {error && (
          <div className="flex flex-wrap items-center gap-2 text-sm text-red-600" data-testid="calc-error">
            <span>{error}</span>
            <button
              type="button"
              onClick={calc}
              disabled={loading}
              className="rounded border border-slate-300 px-2 py-0.5 text-[11px] text-slate-600 hover:bg-slate-50 disabled:opacity-50"
            >
              重试
            </button>
          </div>
        )}

        <button
          onClick={calc}
          disabled={loading}
          className="w-full rounded-lg bg-worker py-3 font-medium text-white hover:opacity-90 disabled:opacity-50"
        >
          {loading ? "计算中…" : "计算"}
        </button>
      </div>

      {/* 结果区：计算明细表 */}
      {result && (
        <div className="mt-6 rounded-2xl bg-worker p-6 text-white" data-testid="calc-result">
          <div className="text-sm opacity-90">{result.label}</div>
          <div className="mt-2 text-4xl font-bold">
            {Number.isFinite(result.amount) ? `¥ ${result.amount.toLocaleString()}` : "—"}
          </div>
          {!Number.isFinite(result.amount) && (
            <div className="mt-2 text-xs text-white/85">
              接口未返回金额，本次结果不完整，请稍后重试。
            </div>
          )}
          {result.capped && (
            <div className="mt-2 inline-block rounded bg-white/15 px-2 py-0.5 text-xs">
              已按社平三倍封顶 / 年限按 12 年计
            </div>
          )}
          {result.breakdown.length > 0 ? (
            <div className="mt-4 overflow-hidden rounded-xl bg-white/10">
              <table className="w-full text-left text-[12.5px]" data-testid="calc-breakdown">
                <tbody>
                  {result.breakdown.map((b, i) => (
                    <tr key={i} className="border-b border-white/10 last:border-0">
                      <td className="px-3 py-2 align-top text-white/85">{b.label}</td>
                      <td className="px-3 py-2 text-right font-medium">{b.value}</td>
                      <td className="px-3 py-2 text-right text-[11px] text-white/55">{b.law}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="mt-4 rounded-xl bg-white/10 px-3 py-2 text-[12px] leading-relaxed text-white/85">
              接口未返回计算明细（breakdown）。金额仍为后端确定性引擎的结果，
              明细可稍后重新计算查看。
            </p>
          )}
          {result.note && <p className="mt-4 text-xs leading-relaxed opacity-80">{result.note}</p>}
        </div>
      )}

      {/* 未计算时的口径说明 + 示例算例，避免页面空荡 */}
      {!result && !loading && (
        <div className="mt-6 rounded-2xl border border-dashed border-slate-200 bg-slate-50 p-5 text-[12.5px] leading-relaxed text-slate-500">
          <div className="font-medium text-slate-600">计算口径说明</div>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            <li>经济补偿 N：每满 1 年算 1 个月；6 个月以上不满 1 年按 1 年；不满 6 个月算半个月。</li>
            <li>违法解除 / 终止按 <strong>2N</strong> 赔偿；未提前 30 日通知的解除加付 1 个月工资（代通知金）。</li>
            <li>月薪高于当地社平工资三倍的，按三倍封顶、年限最高 12 年。</li>
          </ul>
          <div className="mt-3 rounded-lg bg-white p-3 text-slate-600">
            <span className="font-medium text-slate-700">示例：</span>
            干 3 年、月薪 8000 被违法辞退 → N=3，2N = 3 × 8000 × 2 = <strong>¥48,000</strong>。
          </div>
        </div>
      )}

      <p className="mt-4 text-center text-[11px] text-slate-400">
        计算结果仅供参考，具体以劳动仲裁机构 / 法院认定为准 · 不影响「不构成法律意见」边界
      </p>
    </div>
  );
}
