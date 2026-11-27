interface RelationScenario {
  key: string;
  label: string;
  relation_kind: string;
  status: "claim_available" | "evidence_required" | string;
  conclusion: string;
  matched_facts: string[];
  missing_facts: string[];
  party_strategy: string[];
}

interface RelationElement {
  key: string;
  label: string;
  status: "mentioned" | "missing" | string;
  evidence: string[];
  to_collect: string[];
}

/** 用工关系工具结果：条件式结论、责任主体和证据清单，不展示伪精确胜率。 */
export function RelationResult({ result }: { result: Record<string, unknown> }) {
  const scenarios = Array.isArray(result.scenarios)
    ? (result.scenarios as RelationScenario[])
    : [];
  const elements = Array.isArray(result.elements)
    ? (result.elements as RelationElement[])
    : [];
  const articles = Array.isArray(result.articles) ? result.articles : [];

  return (
    <div className="mt-2 space-y-3 rounded-xl border border-indigo-100 bg-indigo-50/30 p-3">
      {scenarios.map((scenario) => (
        <section key={scenario.key} className="rounded-xl border border-indigo-100 bg-white p-3">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[12px] font-semibold text-slate-800">{scenario.label}</span>
            <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] font-medium text-indigo-700">
              {scenario.relation_kind}
            </span>
            <span className={`ml-auto rounded px-1.5 py-0.5 text-[10px] ${
              scenario.status === "claim_available"
                ? "bg-emerald-50 text-emerald-700"
                : "bg-amber-50 text-amber-700"
            }`}>
              {scenario.status === "claim_available" ? "可提出主张" : "需补事实"}
            </span>
          </div>
          <p className="mt-2 text-[11.5px] leading-relaxed text-slate-700">{scenario.conclusion}</p>

          {scenario.matched_facts.length > 0 && (
            <div className="mt-2 flex flex-wrap items-center gap-1 text-[10px] text-slate-500">
              <span>命中原话</span>
              {scenario.matched_facts.map((fact, i) => (
                <span key={`${fact}-${i}`} className="rounded bg-slate-100 px-1.5 py-0.5">“{fact}”</span>
              ))}
            </div>
          )}

          {scenario.missing_facts.length > 0 && (
            <div className="mt-2 rounded-lg bg-amber-50 px-2.5 py-2 text-[10.5px] leading-relaxed text-amber-800">
              还需确认：{scenario.missing_facts.join("；")}
            </div>
          )}

          {scenario.party_strategy.length > 0 && (
            <ul className="mt-2 list-disc space-y-1 pl-4 text-[10.5px] leading-relaxed text-slate-600">
              {scenario.party_strategy.map((item, i) => <li key={i}>{item}</li>)}
            </ul>
          )}
        </section>
      ))}

      <section>
        <div className="flex items-center gap-2">
          <span className="text-[11px] font-semibold text-slate-700">实际用工证据要件</span>
          <span className="text-[10px] text-slate-400">
            已陈述 {String(result.known_elements ?? 0)}/{String(result.total_elements ?? elements.length)} 类
          </span>
          <span className="ml-auto text-[9.5px] text-slate-400">信息完整度，不是胜诉率</span>
        </div>
        <div className="mt-2 grid gap-2 sm:grid-cols-2">
          {elements.map((element) => (
            <div key={element.key} className="rounded-lg border border-slate-200 bg-white p-2.5">
              <div className="flex items-center gap-1.5">
                <span className="text-[11px] font-medium text-slate-700">{element.label}</span>
                <span className={`ml-auto rounded px-1.5 py-0.5 text-[9.5px] ${
                  element.status === "mentioned"
                    ? "bg-emerald-50 text-emerald-700"
                    : "bg-slate-100 text-slate-500"
                }`}>
                  {element.status === "mentioned" ? "原话已提及" : "待补充"}
                </span>
              </div>
              {element.evidence.length > 0 && (
                <div className="mt-1 text-[10px] text-slate-500">
                  原话线索：{element.evidence.join("、")}
                </div>
              )}
              <ul className="mt-1.5 list-disc space-y-0.5 pl-3.5 text-[10px] leading-relaxed text-slate-500">
                {element.to_collect.map((item, i) => <li key={i}>{item}</li>)}
              </ul>
            </div>
          ))}
        </div>
      </section>

      <div className="rounded-lg bg-slate-50 px-2.5 py-2 text-[10px] leading-relaxed text-slate-500">
        {articles.length} 条法条原文已进入本次引用白名单。{String(result.note ?? "")}
      </div>
    </div>
  );
}
