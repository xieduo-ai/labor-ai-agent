"use client";

import dynamic from "next/dynamic";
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
import { CaseForm, TERMINATION_OPTIONS, type CaseFormValues } from "@/components/cases/CaseForm";
import { CaseSidebar } from "@/components/cases/CaseSidebar";
import { DeadlineList } from "@/components/cases/DeadlineList";
import { AmountList } from "@/components/cases/AmountList";
import { EvidencePanel } from "@/components/cases/EvidencePanel";
import { VersionList } from "@/components/cases/VersionList";
import { IssueCard } from "@/components/cases/IssueCard";
import { Badge, Card, CASE_STATUS } from "@/components/cases/shared";
import { useAgentStore } from "@/lib/store";

// 文书与策略面板在首屏之下，按需加载，减少首屏 JS。
const DocumentPanel = dynamic(
  () => import("@/components/cases/DocumentPanel").then((m) => m.DocumentPanel),
  { ssr: false, loading: () => <div className="text-[11.5px] text-white/35">文书面板加载中…</div> }
);
const StrategyPanel = dynamic(
  () => import("@/components/cases/StrategyPanel").then((m) => m.StrategyPanel),
  { ssr: false, loading: () => <div className="text-[11.5px] text-white/35">策略面板加载中…</div> }
);

const EMPTY_FORM: CaseFormValues = {
  text: "",
  wage: "",
  years: "",
  start: "",
  end: "",
  region: "",
  scenario: "",
};

function factText(record: CaseRecord | null, key: string): string {
  const value = record?.facts?.[key]?.value;
  return value == null ? "" : String(value);
}

export default function CasesPage() {
  const [items, setItems] = useState<CaseListItem[]>([]);
  const [query, setQuery] = useState("");
  const [listLoading, setListLoading] = useState(true);

  // 选中案件放到 Zustand（sessionStorage 持久化）：刷新后仍回到上次看的案件。
  // 注意用两个独立 selector，不要返回新数组，否则 useSyncExternalStore 会判定快照不稳定。
  const selectedId = useAgentStore((s) => s.selectedCaseId);
  const setSelectedId = useAgentStore((s) => s.setSelectedCaseId);
  const [caseData, setCaseData] = useState<CaseRecord | null>(null);
  const [strategy, setStrategy] = useState<CaseStrategy | null>(null);
  const [versions, setVersions] = useState<VersionItem[]>([]);
  const [detailLoading, setDetailLoading] = useState(false);
  const [analysis, setAnalysis] = useState<CaseAnalysisResponse | null>(null);

  const [form, setForm] = useState<CaseFormValues>(EMPTY_FORM);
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

  // 首屏：恢复会话状态 → 拉案件列表 → 自动打开上次看的案件。
  // 放在 fetchCaseBundle 之后，避免在依赖数组里引用尚未初始化的 const。
  useEffect(() => {
    let cancelled = false;
    async function loadInitial() {
      // Zustand 开了 skipHydration，这里先显式恢复 sessionStorage
      await useAgentStore.persist.rehydrate();
      const persistedId = useAgentStore.getState().selectedCaseId;
      try {
        const res = await listCases({ limit: 50 });
        if (cancelled) return;
        setItems(res.cases);
        if (!persistedId) return;
        // 上次的案件还在就自动打开；已删除则清掉选中态，不留悬空高亮
        if (res.cases.some((c) => c.case_id === persistedId)) {
          setFormOpen(false);
          void fetchCaseBundle(persistedId);
        } else {
          useAgentStore.getState().setSelectedCaseId(null);
        }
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
  }, [fetchCaseBundle]);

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
    [query, refreshList, setSelectedId]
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

    // 「解除情形」选了就等价于用户陈述了该解除理由：写入事实并用闭集焦点作种子，
    // 这样即使不写案件叙述，也能出金额与文书。
    const scenario = TERMINATION_OPTIONS.find((item) => item.value === form.scenario);
    if (scenario?.reason) facts.termination_reason = scenario.reason;

    setAnalyzing(true);
    try {
      const res = await analyzeCase({
        text: form.text,
        facts,
        region: form.region.trim(),
        use_llm: useLlm,
        case_id: selectedId ?? undefined,
        issue_keys: scenario && scenario.issues.length > 0 ? [...scenario.issues] : undefined,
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
  const terminationType = factText(caseData, "termination_type");

  return (
    <div className="flex flex-1 flex-col bg-[#081020] text-white lg:flex-row">
      <CaseSidebar
        items={items}
        query={query}
        listLoading={listLoading}
        selectedId={selectedId}
        onQueryChange={setQuery}
        onRefresh={() => void refreshList(query)}
        onSelect={selectCase}
        onNew={startNew}
      />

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
                    {terminationType && <Badge tone="amber">解除情形：{terminationType}</Badge>}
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

          <CaseForm
            form={form}
            onChange={(patch) => setForm((prev) => ({ ...prev, ...patch }))}
            useLlm={useLlm}
            onUseLlmChange={setUseLlm}
            analyzing={analyzing}
            formOpen={formOpen}
            hasCase={Boolean(caseData)}
            analysis={analysis}
            onToggle={() => setFormOpen(false)}
            onContinue={openContinue}
            onRun={() => void runAnalysis()}
          />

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
            <DeadlineList deadlines={caseData.deadlines} />
          )}

          {caseData && caseData.amounts.length > 0 && <AmountList amounts={caseData.amounts} />}

          {caseData && (
            <EvidencePanel
              evidence={allEvidence}
              busyKey={evidenceBusy}
              onChange={(key, status) => void changeEvidence(key, status)}
            />
          )}

          {caseData && (
            <DocumentPanel
              key={caseData.case_id}
              caseId={caseData.case_id}
              documents={caseData.documents}
              narrative={caseData.dispute_summary || form.text}
              onSaved={handleDocumentSaved}
              onError={setError}
              onNeedFacts={openContinue}
            />
          )}

          {caseData && (
            <VersionList
              versions={versions}
              onRollback={(version) => void handleRollback(version)}
            />
          )}
        </div>
      </main>
    </div>
  );
}
