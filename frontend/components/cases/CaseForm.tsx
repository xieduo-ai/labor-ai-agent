"use client";

import type { CaseAnalysisResponse } from "@/lib/cases";

export interface CaseFormValues {
  text: string;
  wage: string;
  years: string;
  start: string;
  end: string;
  region: string;
  scenario: string;
}

/**
 * 解除情形闭集。用户选一项就等价于「陈述了该解除理由」：
 * — reason 写入 termination_reason 事实（决定金额口径，见 src/termination.py）
 * — issues 作为焦点种子传给后端（不写叙述也能出案件与文书）
 */
export const TERMINATION_OPTIONS = [
  { value: "", label: "暂不确定（按叙述判断）", reason: "", issues: [] as string[] },
  {
    value: "illegal",
    label: "违法解除（无理由辞退 / 末位淘汰）",
    reason: "公司无正当理由将我辞退",
    issues: ["illegal_termination"],
  },
  {
    value: "negotiate",
    label: "协商一致解除（公司提出）",
    reason: "公司提出协商一致解除劳动合同",
    issues: ["severance"],
  },
  { value: "layoff", label: "经济性裁员", reason: "公司进行经济性裁员", issues: ["severance"] },
  {
    value: "incompetent",
    label: "不能胜任工作解除",
    reason: "公司以不能胜任工作、经培训或调岗仍不能胜任为由解除",
    issues: ["severance"],
  },
  {
    value: "objective",
    label: "客观情况重大变化解除",
    reason: "公司以客观情况发生重大变化为由解除劳动合同",
    issues: ["severance"],
  },
  {
    value: "probation_fail",
    label: "试用期不符合录用条件（合法解除）",
    reason: "公司以试用期被证明不符合录用条件为由解除",
    issues: ["severance"],
  },
  {
    value: "serious_violation",
    label: "严重违纪（合法解除）",
    reason: "公司以严重违反规章制度为由解除",
    issues: ["severance"],
  },
] as const;

interface CaseFormProps {
  form: CaseFormValues;
  onChange: (patch: Partial<CaseFormValues>) => void;
  useLlm: boolean;
  onUseLlmChange: (value: boolean) => void;
  analyzing: boolean;
  formOpen: boolean;
  hasCase: boolean;
  analysis: CaseAnalysisResponse | null;
  onToggle: () => void;
  onContinue: () => void;
  onRun: () => void;
}

const inputClass =
  "w-full rounded-lg border border-white/10 bg-white/5 px-3 py-2 text-[12.5px] text-white outline-none placeholder:text-white/30 focus:border-amber-400/50";

function InfoList({
  title,
  items,
  tone,
}: {
  title: string;
  items: string[];
  tone: "amber" | "blue";
}) {
  const cls = tone === "amber" ? "text-amber-300/85" : "text-sky-300/85";
  return (
    <div>
      <div className="text-[11px] font-medium tracking-wide text-white/45">{title}</div>
      <ul className={`mt-1 space-y-1 text-[11.5px] leading-relaxed ${cls}`}>
        {items.map((item, i) => (
          <li key={i}>· {item}</li>
        ))}
      </ul>
    </div>
  );
}

/** 新建 / 续办表单与分析反馈。 */
export function CaseForm({
  form,
  onChange,
  useLlm,
  onUseLlmChange,
  analyzing,
  formOpen,
  hasCase,
  analysis,
  onToggle,
  onContinue,
  onRun,
}: CaseFormProps) {
  return (
    <section className="rounded-2xl border border-white/10 bg-white/5 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-[13px] font-medium tracking-wide text-white/80">
          {hasCase ? "续办 / 补充事实" : "案件分析"}
        </h2>
        {hasCase && formOpen && (
          <button
            type="button"
            onClick={onToggle}
            className="text-[11px] text-white/40 hover:text-white/70"
          >
            收起
          </button>
        )}
      </div>

      {!formOpen && hasCase ? (
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <p className="text-[12px] leading-relaxed text-white/45">
            在已有案件上补充新事实，焦点、金额与文书会沿用。
          </p>
          <button
            type="button"
            onClick={onContinue}
            className="rounded-lg border border-amber-400/40 bg-amber-400/10 px-3 py-1.5 text-[11.5px] font-medium text-amber-300 transition-colors hover:bg-amber-400/20"
          >
            续办 / 补充事实
          </button>
        </div>
      ) : (
        <div className="mt-3 space-y-3">
          <div>
            <label htmlFor="case-text" className="text-[11.5px] font-medium text-white/55">
              案件叙述
            </label>
            <textarea
              id="case-text"
              value={form.text}
              onChange={(e) => onChange({ text: e.target.value })}
              rows={4}
              placeholder="例如：我在某公司工作 3 年，月薪 8000 元，2025 年 1 月 1 日公司以「末位淘汰」为由将我辞退，未提前通知，也未支付任何补偿。"
              className="mt-1 w-full resize-y rounded-lg border border-white/10 bg-white/5 px-3 py-2 text-[12.5px] leading-relaxed text-white outline-none placeholder:text-white/25 focus:border-amber-400/50"
            />
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <label htmlFor="case-wage" className="text-[11.5px] font-medium text-white/55">
                月薪（元）
              </label>
              <input
                id="case-wage"
                type="number"
                value={form.wage}
                onChange={(e) => onChange({ wage: e.target.value })}
                placeholder="例如 8000"
                className={`mt-1 ${inputClass}`}
              />
            </div>
            <div>
              <label htmlFor="case-years" className="text-[11.5px] font-medium text-white/55">
                工作年限（年）
              </label>
              <input
                id="case-years"
                type="number"
                step="0.5"
                value={form.years}
                onChange={(e) => onChange({ years: e.target.value })}
                placeholder="例如 3"
                className={`mt-1 ${inputClass}`}
              />
            </div>
            <div>
              <label htmlFor="case-scenario" className="text-[11.5px] font-medium text-white/55">
                解除情形
              </label>
              <select
                id="case-scenario"
                value={form.scenario}
                onChange={(e) => onChange({ scenario: e.target.value })}
                className={`mt-1 ${inputClass}`}
              >
                {TERMINATION_OPTIONS.map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="case-region" className="text-[11.5px] font-medium text-white/55">
                地区
              </label>
              <input
                id="case-region"
                type="text"
                value={form.region}
                onChange={(e) => onChange({ region: e.target.value })}
                placeholder="例如 北京"
                className={`mt-1 ${inputClass}`}
              />
            </div>
            <div>
              <label htmlFor="case-start" className="text-[11.5px] font-medium text-white/55">
                入职日期
              </label>
              <input
                id="case-start"
                type="date"
                value={form.start}
                onChange={(e) => onChange({ start: e.target.value })}
                className={`mt-1 ${inputClass}`}
              />
            </div>
            <div>
              <label htmlFor="case-end" className="text-[11.5px] font-medium text-white/55">
                解除日期
              </label>
              <input
                id="case-end"
                type="date"
                value={form.end}
                onChange={(e) => onChange({ end: e.target.value })}
                className={`mt-1 ${inputClass}`}
              />
            </div>
          </div>

          <label className="flex items-center gap-2 text-[12px] text-white/60">
            <input
              type="checkbox"
              checked={useLlm}
              onChange={(e) => onUseLlmChange(e.target.checked)}
              className="accent-amber-400"
            />
            调用模型抽取事实（关闭则只用规则与关键词）
          </label>

          <button
            type="button"
            onClick={onRun}
            disabled={analyzing}
            className="w-full rounded-lg bg-amber-400 py-2.5 text-[13px] font-semibold text-[#081020] transition-opacity hover:opacity-90 disabled:opacity-50 sm:w-auto sm:px-8"
          >
            {analyzing ? "分析中…" : "分析并保存"}
          </button>
        </div>
      )}

      {analysis &&
        (analysis.warnings.length > 0 ||
          analysis.missing_facts.length > 0 ||
          analysis.next_questions.length > 0) && (
          <div className="mt-4 grid gap-3 border-t border-white/10 pt-4 md:grid-cols-3">
            {analysis.warnings.length > 0 && (
              <InfoList title="提示" items={analysis.warnings} tone="amber" />
            )}
            {analysis.missing_facts.length > 0 && (
              <InfoList title="缺失事实" items={analysis.missing_facts} tone="amber" />
            )}
            {analysis.next_questions.length > 0 && (
              <InfoList title="下一步需要确认" items={analysis.next_questions} tone="blue" />
            )}
          </div>
        )}
    </section>
  );
}
