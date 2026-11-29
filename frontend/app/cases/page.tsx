"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { errMessage } from "@/lib/api";
import {
  analyzeCase,
  deleteCase,
  getCase,
  getStrategy,
  listCases,
  listVersions,
  rollbackCase,
  updateEvidence,
  type CaseAnalysisResponse,
  type CaseEvidence,
  type CaseListItem,
  type CaseRecord,
  type CaseStrategy,
  type VersionItem,
} from "@/lib/cases";
import { DocumentPanel } from "@/components/cases/DocumentPanel";
import { IssueCard } from "@/components/cases/IssueCard";
import { StrategyPanel } from "@/components/cases/StrategyPanel";
import {
  Badge,
  Card,
  CASE_STATUS,
  DEADLINE_STATUS,
  EVIDENCE_STATUS,
  metaOf,
  money,
} from "@/components/cases/shared";

interface CaseForm {
  text: string;
  wage: string;
  years: string;
  start: string;
  end: string;
  region: string;
}

const EMPTY_FORM: CaseForm = {
  text: "",
  wage: "",
  years: "",
  start: "",
  end: "",
  region: "",
};

const inputClass =
  "w-full rounded-lg border border-white/10 bg-white/5 px-3 py-2 text-[12.5px] text-white outline-none placeholder:text-white/30 focus:border-amber-400/50";

function factText(record: CaseRecord | null, key: string): string {
  const value = record?.facts?.[key]?.value;
  return value == null ? "" : String(value);
}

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

export default function CasesPage() {
  const [items, setItems] = useState<CaseListItem[]>([]);
  const [query, setQuery] = useState("");
  const [listLoading, setListLoading] = useState(true);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [caseData, setCaseData] = useState<CaseRecord | null>(null);
  const [strategy, setStrategy] = useState<CaseStrategy | null>(null);
  const [versions, setVersions] = useState<VersionItem[]>([]);
  const [detailLoading, setDetailLoading] = useState(false);
  const [analysis, setAnalysis] = useState<CaseAnalysisResponse | null>(null);

  const [form, setForm] = useState<CaseForm>(EMPTY_FORM);
  const [formOpen, setFormOpen] = useState(true);
  const [useLlm, setUseLlm] = useState(true);
  const [analyzing, setAnalyzing] = useState(false);

  const [evidenceBusy, setEvidenceBusy] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const refreshList = useCallback(async (q: string) => {
    setListLoading(true);
    setError("");
    try {
      const res = await listCases({ query: q.trim() || undefined, limit: 50 });
      setItems(res.cases);
    } catch (e) {
      setError(errMessage(e));
    } finally {
      setListLoading(false);
    }
  }, []);

  // 首屏加载列表：放在 async 里，避免在 effect 中同步 setState（react-hooks 规则）。
  useEffect(() => {
    let cancelled = false;
    async function loadInitial() {
      try {
        const res = await listCases({ limit: 50 });
        if (!cancelled) setItems(res.cases);
      } catch (e) {
        if (!cancelled) setError(errMessage(e));
      } finally {
        if (!cancelled) setListLoading(false);
      }
    }
    void loadInitial();
    return () => {
      cancelled = true;
    };
  }, []);

  const fetchCaseBundle = useCallback(async (id: string) => {
    setDetailLoading(true);
    try {
      const [detail, nextStrategy, nextVersions] = await Promise.allSettled([
        getCase(id),
        getStrategy(id),
        listVersions(id),
      ]);
      if (detail.status === "rejected") throw detail.reason;
      setCaseData(detail.value.case);
      setStrategy(nextStrategy.status === "fulfilled" ? nextStrategy.value : null);
      setVersions(nextVersions.status === "fulfilled" ? nextVersions.value.versions : []);
    } catch (e) {
      setError(errMessage(e));
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const applyAnalysis = useCallback(
    async (res: CaseAnalysisResponse) => {
      setAnalysis(res);
      setCaseData(res.case);
      setSelectedId(res.case.case_id);
      setNotice(res.saved ? `分析完成，已保存为 v${res.saved.version}` : "分析完成（未落库）");
      const [nextStrategy, nextVersions] = await Promise.allSettled([
        getStrategy(res.case.case_id),
        listVersions(res.case.case_id),
      ]);
      setStrategy(nextStrategy.status === "fulfilled" ? nextStrategy.value : null);
      setVersions(nextVersions.status === "fulfilled" ? nextVersions.value.versions : []);
      await refreshList(query);
    },
    [query, refreshList]
  );

  function selectCase(id: string) {
    setSelectedId(id);
    setCaseData(null);
    setStrategy(null);
    setVersions([]);
    setAnalysis(null);
    setForm(EMPTY_FORM);
    setFormOpen(false);
    setNotice("");
    setError("");
    void fetchCaseBundle(id);
  }

  function startNew() {
    setSelectedId(null);
    setCaseData(null);
    setStrategy(null);
    setVersions([]);
    setAnalysis(null);
    setForm(EMPTY_FORM);
    setFormOpen(true);
    setNotice("");
    setError("");
  }

  function openContinue() {
    if (caseData) {
      setForm((prev) => ({
        ...prev,
        wage: factText(caseData, "monthly_wage"),
        years: factText(caseData, "work_years"),
        start: factText(caseData, "employment_start"),
        end: factText(caseData, "termination_date"),
        region: caseData.region || prev.region,
      }));
    }
    setFormOpen(true);
  }

  async function runAnalysis() {
    setError("");
    setNotice("");
    if (!form.text.trim() && !selectedId && !form.wage.trim() && !form.years.trim()) {
      setError("请先填写案件叙述，或至少提供月薪 / 工作年限");
      return;
    }

    const facts: Record<string, unknown> = {};
    if (form.wage.trim()) facts.monthly_wage = Number(form.wage);
    if (form.years.trim()) facts.work_years = Number(form.years);
    if (form.start) facts.employment_start = form.start;
    if (form.end) facts.termination_date = form.end;
    if (form.region.trim()) facts.region = form.region.trim();

    setAnalyzing(true);
    try {
      const res = await analyzeCase({
        text: form.text,
        facts,
        region: form.region.trim(),
        use_llm: useLlm,
        case_id: selectedId ?? undefined,
      });
      setFormOpen(false);
      await applyAnalysis(res);
    } catch (e) {
      setError(errMessage(e));
    } finally {
      setAnalyzing(false);
    }
  }

  async function reanalyze() {
    if (!caseData) return;
    setError("");
    setNotice("");
    const facts: Record<string, unknown> = {};
    for (const [key, fact] of Object.entries(caseData.facts)) {
      if (fact.value != null) facts[key] = fact.value;
    }
    setAnalyzing(true);
    try {
      const res = await analyzeCase({
        case_id: caseData.case_id,
        facts,
        region: caseData.region,
        use_llm: useLlm,
      });
      await applyAnalysis(res);
    } catch (e) {
      setError(errMessage(e));
    } finally {
      setAnalyzing(false);
    }
  }

  async function changeEvidence(key: string, status: string) {
    if (!caseData) return;
    setEvidenceBusy(key);
    setError("");
    setNotice("");
    try {
      const res = await updateEvidence(caseData.case_id, { [key]: status });
      setCaseData(res.case);
      const [nextStrategy, nextVersions] = await Promise.allSettled([
        getStrategy(res.case.case_id),
        listVersions(res.case.case_id),
      ]);
      setStrategy(nextStrategy.status === "fulfilled" ? nextStrategy.value : null);
      setVersions(nextVersions.status === "fulfilled" ? nextVersions.value.versions : []);
      setNotice("证据状态已更新，要件与金额已重算");
      await refreshList(query);
    } catch (e) {
      setError(errMessage(e));
    } finally {
      setEvidenceBusy(null);
    }
  }

  async function handleDocumentSaved() {
    if (!caseData) return;
    await fetchCaseBundle(caseData.case_id);
    await refreshList(query);
    setNotice("文书已生成并保存");
  }

  async function handleDelete() {
    if (!caseData) return;
    if (!window.confirm(`确定删除案件「${caseData.title}」？删除后所有版本不可恢复。`)) return;
    setError("");
    setNotice("");
    try {
      await deleteCase(caseData.case_id);
      setSelectedId(null);
      setCaseData(null);
      setStrategy(null);
      setVersions([]);
      setAnalysis(null);
      setForm(EMPTY_FORM);
      setFormOpen(true);
      setNotice("案件已删除");
      await refreshList(query);
    } catch (e) {
      setError(errMessage(e));
    }
  }

  async function handleRollback(version: number) {
    if (!caseData) return;
    if (!window.confirm(`确定回滚到 v${version}？将生成一个新的当前版本，历史版本仍保留。`)) return;
    setError("");
    setNotice("");
    try {
      await rollbackCase(caseData.case_id, version);
      await fetchCaseBundle(caseData.case_id);
      await refreshList(query);
      setNotice(`已回滚到 v${version}，并生成新的当前版本`);
    } catch (e) {
      setError(errMessage(e));
    }
  }

  const allEvidence = useMemo(() => {
    const map = new Map<string, CaseEvidence>();
    for (const issue of caseData?.issues ?? []) {
      for (const evidence of issue.evidence) {
        if (!map.has(evidence.key)) map.set(evidence.key, evidence);
      }
    }
    return [...map.values()];
  }, [caseData]);

  const selectedItem = items.find((item) => item.case_id === selectedId);
  const currentVersion =
    versions[0]?.version ?? selectedItem?.version ?? analysis?.saved?.version ?? null;

  return (
    <div className="flex flex-1 flex-col bg-[#081020] text-white lg:flex-row">
      <aside className="w-full shrink-0 border-b border-white/10 bg-[#0a1424] px-4 py-5 lg:w-[320px] lg:border-b-0 lg:border-r">
        <div className="flex items-center justify-between">
          <h1 className="text-[15px] font-semibold tracking-wide text-white/90">案件工作台</h1>
          <span className="text-[10.5px] text-white/35">{items.length} 个案件</span>
        </div>

        <div className="mt-4 flex gap-2">
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") void refreshList(query);
            }}
            placeholder="搜索标题 / 地区"
            className="min-w-0 flex-1 rounded-lg border border-white/10 bg-white/5 px-3 py-2 text-[12.5px] text-white outline-none placeholder:text-white/30 focus:border-amber-400/50"
          />
          <button
            type="button"
            onClick={() => void refreshList(query)}
            disabled={listLoading}
            className="shrink-0 rounded-lg border border-white/15 px-3 py-2 text-[12px] text-white/65 transition-colors hover:border-white/30 hover:text-white/90 disabled:opacity-40"
          >
            {listLoading ? "刷新中" : "刷新"}
          </button>
        </div>

        <button
          type="button"
          onClick={startNew}
          className="mt-2 w-full rounded-lg border border-amber-400/40 bg-amber-400/10 px-3 py-2 text-[12.5px] font-medium text-amber-300 transition-colors hover:bg-amber-400/20"
        >
          新建案件
        </button>

        <div className="mt-4 space-y-2 lg:max-h-[calc(100vh-15rem)] lg:overflow-y-auto lg:pr-1">
          {!listLoading && items.length === 0 && (
            <div className="rounded-xl border border-dashed border-white/10 p-4 text-[11.5px] leading-relaxed text-white/35">
              暂无案件。点击「新建案件」，描述事实后由后端分析并保存。
            </div>
          )}
          {items.map((item) => {
            const active = item.case_id === selectedId;
            return (
              <button
                key={item.case_id}
                type="button"
                onClick={() => selectCase(item.case_id)}
                className={`w-full rounded-xl border p-3 text-left transition-colors ${
                  active
                    ? "border-amber-400/40 bg-amber-400/[0.08]"
                    : "border-white/10 bg-white/[0.03] hover:border-white/20"
                }`}
              >
                <div className="flex items-start gap-2">
                  <span className="min-w-0 flex-1 truncate text-[12.5px] font-medium text-white/85">
                    {item.title}
                  </span>
                  <Badge tone={item.status === "documented" ? "green" : "gray"}>
                    {CASE_STATUS[item.status] ?? item.status}
                  </Badge>
                </div>
                <div className="mt-1.5 text-[10.5px] text-white/40">
                  焦点 {item.summary.issues} · 金额 {item.summary.amounts} · 紧急期限{" "}
                  {item.summary.urgent}
                </div>
                <div className="mt-1 text-[10px] text-white/30">{item.updated_at}</div>
              </button>
            );
          })}
        </div>
      </aside>

      <main className="min-w-0 flex-1">
        <div className="mx-auto max-w-5xl space-y-5 px-4 py-6 sm:px-6">
          {error && (
            <div className="rounded-xl border border-red-400/30 bg-red-500/10 px-4 py-3 text-[12.5px] leading-relaxed text-red-200">
              {error}
            </div>
          )}
          {notice && (
            <div className="rounded-xl border border-emerald-400/25 bg-emerald-500/10 px-4 py-3 text-[12.5px] text-emerald-200">
              {notice}
            </div>
          )}

          {detailLoading && !caseData && (
            <div className="rounded-2xl border border-white/10 bg-white/5 p-6 text-[12.5px] text-white/45">
              案件加载中…
            </div>
          )}

          {!caseData && !detailLoading && (
            <div className="rounded-2xl border border-white/10 bg-white/5 p-5">
              <div className="text-[15px] font-medium text-white/90">新建案件</div>
              <p className="mt-1 text-[12px] leading-relaxed text-white/45">
                描述纠纷经过，后端会抽取事实、匹配争议焦点、计算金额并保存为可续办、可回滚的案件。
              </p>
            </div>
          )}

          {caseData && (
            <section className="rounded-2xl border border-white/10 bg-white/5 p-5">
              <div className="flex flex-wrap items-start gap-3">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h1 className="text-[18px] font-semibold text-white/95">{caseData.title}</h1>
                    <Badge tone={caseData.status === "documented" ? "green" : "gray"}>
                      {CASE_STATUS[caseData.status] ?? caseData.status}
                    </Badge>
                    {currentVersion != null && <Badge tone="blue">v{currentVersion}</Badge>}
                  </div>
                  <div className="mt-1.5 text-[11px] text-white/40">
                    {caseData.region && <>地区 {caseData.region} · </>}
                    更新于 {caseData.updated_at}
                  </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => void reanalyze()}
                    disabled={analyzing}
                    className="rounded-lg border border-white/15 px-3 py-1.5 text-[11.5px] text-white/70 transition-colors hover:border-white/30 hover:text-white/90 disabled:opacity-40"
                  >
                    {analyzing ? "分析中…" : "重新分析"}
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDelete()}
                    className="rounded-lg border border-red-400/30 px-3 py-1.5 text-[11.5px] text-red-300 transition-colors hover:border-red-400/60 hover:text-red-200"
                  >
                    删除
                  </button>
                </div>
              </div>
              {detailLoading && (
                <div className="mt-2 text-[11px] text-white/35">正在刷新案件数据…</div>
              )}
            </section>
          )}

          <section className="rounded-2xl border border-white/10 bg-white/5 p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-[13px] font-medium tracking-wide text-white/80">
                {caseData ? "续办 / 补充事实" : "案件分析"}
              </h2>
              {caseData && formOpen && (
                <button
                  type="button"
                  onClick={() => setFormOpen(false)}
                  className="text-[11px] text-white/40 hover:text-white/70"
                >
                  收起
                </button>
              )}
            </div>

            {!formOpen && caseData ? (
              <div className="mt-2 flex flex-wrap items-center gap-3">
                <p className="text-[12px] leading-relaxed text-white/45">
                  在已有案件上补充新事实，焦点、金额与文书会沿用。
                </p>
                <button
                  type="button"
                  onClick={openContinue}
                  className="rounded-lg border border-amber-400/40 bg-amber-400/10 px-3 py-1.5 text-[11.5px] font-medium text-amber-300 transition-colors hover:bg-amber-400/20"
                >
                  续办 / 补充事实
                </button>
              </div>
            ) : (
              <div className="mt-3 space-y-3">
                <div>
                  <label
                    htmlFor="case-text"
                    className="text-[11.5px] font-medium text-white/55"
                  >
                    案件叙述
                  </label>
                  <textarea
                    id="case-text"
                    value={form.text}
                    onChange={(e) => setForm((prev) => ({ ...prev, text: e.target.value }))}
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
                      onChange={(e) => setForm((prev) => ({ ...prev, wage: e.target.value }))}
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
                      onChange={(e) => setForm((prev) => ({ ...prev, years: e.target.value }))}
                      placeholder="例如 3"
                      className={`mt-1 ${inputClass}`}
                    />
                  </div>
                  <div>
                    <label htmlFor="case-region" className="text-[11.5px] font-medium text-white/55">
                      地区
                    </label>
                    <input
                      id="case-region"
                      type="text"
                      value={form.region}
                      onChange={(e) => setForm((prev) => ({ ...prev, region: e.target.value }))}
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
                      onChange={(e) => setForm((prev) => ({ ...prev, start: e.target.value }))}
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
                      onChange={(e) => setForm((prev) => ({ ...prev, end: e.target.value }))}
                      className={`mt-1 ${inputClass}`}
                    />
                  </div>
                </div>

                <label className="flex items-center gap-2 text-[12px] text-white/60">
                  <input
                    type="checkbox"
                    checked={useLlm}
                    onChange={(e) => setUseLlm(e.target.checked)}
                    className="accent-amber-400"
                  />
                  调用模型抽取事实（关闭则只用规则与关键词）
                </label>

                <button
                  type="button"
                  onClick={() => void runAnalysis()}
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

          {caseData && strategy && <StrategyPanel strategy={strategy} />}

          {caseData && caseData.issues.length > 0 && (
            <Card title={`争议焦点（${caseData.issues.length}）`}>
              <div className="space-y-2">
                {caseData.issues.map((issue) => (
                  <IssueCard key={issue.issue_id} issue={issue} amounts={caseData.amounts} />
                ))}
              </div>
            </Card>
          )}

          {caseData && caseData.deadlines.length > 0 && (
            <Card title={`期限（${caseData.deadlines.length}）`}>
              <div className="space-y-1.5">
                {caseData.deadlines.map((deadline) => {
                  const status = metaOf(DEADLINE_STATUS, deadline.status);
                  const rowTone =
                    deadline.status === "expired"
                      ? "border-red-400/25 bg-red-500/[0.06]"
                      : deadline.status === "urgent"
                        ? "border-amber-400/25 bg-amber-400/[0.06]"
                        : "border-white/10 bg-white/[0.03]";
                  const dayTone =
                    deadline.status === "expired"
                      ? "text-red-300"
                      : deadline.status === "urgent"
                        ? "text-amber-300"
                        : "text-white/55";
                  return (
                    <div
                      key={deadline.deadline_id}
                      className={`flex flex-wrap items-center gap-2 rounded-lg border px-3 py-2 ${rowTone}`}
                    >
                      <span className="text-[12.5px] text-white/80">{deadline.label}</span>
                      <Badge tone={status.tone}>{status.label}</Badge>
                      <span className="ml-auto text-[11.5px] text-white/55">
                        {deadline.due_date ?? "—"}
                      </span>
                      <span className={`w-[96px] text-right text-[11.5px] ${dayTone}`}>
                        {deadline.days_left == null
                          ? "天数未知"
                          : deadline.days_left >= 0
                            ? `剩余 ${deadline.days_left} 天`
                            : `已超 ${Math.abs(deadline.days_left)} 天`}
                      </span>
                    </div>
                  );
                })}
              </div>
            </Card>
          )}

          {caseData && caseData.amounts.length > 0 && (
            <Card title={`金额（${caseData.amounts.length}）`}>
              <div className="space-y-3">
                {caseData.amounts.map((amount) => (
                  <div
                    key={amount.amount_id}
                    className="rounded-xl border border-white/10 bg-white/[0.03] p-3"
                  >
                    <div className="flex flex-wrap items-baseline gap-2">
                      <span className="text-[12.5px] text-white/80">{amount.label}</span>
                      <span className="text-[15px] font-semibold text-amber-300">
                        {money(amount.result)}
                      </span>
                    </div>
                    <div className="mt-1 font-mono text-[11px] text-white/45">{amount.formula}</div>
                    {amount.breakdown.length > 0 && (
                      <table className="mt-2 w-full text-left text-[11px]">
                        <tbody>
                          {amount.breakdown.map((row, i) => (
                            <tr key={i} className="border-t border-white/5">
                              <td className="py-1 pr-3 text-white/55">{row.label}</td>
                              <td className="py-1 pr-3 text-right text-white/75">{row.value}</td>
                              <td className="py-1 text-right text-white/30">{row.law}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                  </div>
                ))}
              </div>
            </Card>
          )}

          {caseData && (
            <Card title="证据">
              {allEvidence.length === 0 ? (
                <div className="text-[11.5px] text-white/35">暂无需要核对的证据</div>
              ) : (
                <div className="space-y-1.5">
                  {allEvidence.map((evidence) => {
                    const status = metaOf(EVIDENCE_STATUS, evidence.status);
                    const busy = evidenceBusy === evidence.key;
                    return (
                      <div
                        key={evidence.key}
                        className="flex flex-wrap items-center gap-2 rounded-lg bg-white/[0.03] px-3 py-2"
                      >
                        <span className="text-[12px] text-white/75">{evidence.label}</span>
                        <Badge tone={status.tone}>{status.label}</Badge>
                        {busy && <span className="text-[10.5px] text-white/35">重算中…</span>}
                        <select
                          value={EVIDENCE_STATUS[evidence.status] ? evidence.status : "missing"}
                          disabled={busy}
                          onChange={(e) => void changeEvidence(evidence.key, e.target.value)}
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
          )}

          {caseData && (
            <DocumentPanel
              key={caseData.case_id}
              caseId={caseData.case_id}
              documents={caseData.documents}
              onSaved={handleDocumentSaved}
              onError={setError}
            />
          )}

          {caseData && (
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
                      <span className="ml-auto text-[10.5px] text-white/30">
                        {version.created_at}
                      </span>
                      <button
                        type="button"
                        onClick={() => void handleRollback(version.version)}
                        className="rounded border border-white/15 px-2 py-0.5 text-[10.5px] text-white/60 transition-colors hover:border-white/30 hover:text-white/90"
                      >
                        回滚到此版本
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          )}
        </div>
      </main>
    </div>
  );
}
