import { expect, test } from "@playwright/test";

/**
 * 仲裁申请书端到端：填月薪 / 工龄 / 解除情形 → 分析 → 生成文书 → 复制 / 下载。
 *
 * 后端接口全部用 page.route 打桩（与项目其它 E2E 一致）：这里验证的是
 * 「表单 → 请求参数 → 文书展示 → 下载文件名」这条前端链路；
 * 文书内容本身（金额 48,000、条号第八十七条、文件名日期+情形）由
 * eval/test_document_flow.py 用真实生成器离线校验。
 */

const CASE_ID = "case_e2e_arbitration";
const DATE_TAG = "20261226";

const DOC_CONTENT = [
  "# 劳动人事争议仲裁申请书",
  "",
  "## 申请人",
  "姓名：（待补充）",
  "",
  "## 被申请人",
  "名称：（待补充）",
  "",
  "## 仲裁请求",
  "",
  "1. 请求裁决被申请人支付违法解除劳动合同赔偿金（2N）人民币48,000元。",
  "",
  "## 事实与理由",
  "",
  "申请人离职前月工资为8,000元，在被申请人处工作3年。",
  "",
  "## 法律依据",
  "",
  "- 《中华人民共和国劳动合同法》第八十七条、第四十七条",
  "",
  "## 落款",
  "",
  "申请人（签名）：",
].join("\n");

const FACT = (key: string, label: string, value: unknown, unit: string) => ({
  key,
  label,
  value,
  unit,
  status: "confirmed",
  provenance: { source: "user", turn: null, quote: "", document_id: "", verified: true },
  notes: "",
});

function caseRecord() {
  return {
    case_id: CASE_ID,
    title: "公司无正当理由将我辞退",
    status: "analyzed",
    region: "",
    relationship: "",
    dispute_summary: "",
    parties: [],
    events: [],
    facts: {
      monthly_wage: FACT("monthly_wage", "月工资", 8000, "元/月"),
      work_years: FACT("work_years", "本单位工作年限", 3, "年"),
      termination_type: FACT("termination_type", "解除或终止类型", "违法解除", ""),
    },
    issues: [],
    deadlines: [],
    amounts: [
      {
        amount_id: "amt_e2e",
        scenario: "illegal",
        label: "违法解除劳动合同赔偿金（2N）",
        inputs: { monthly_wage: 8000, work_years: 3 },
        result: 48000,
        formula: "3 × 8000 × 2",
        breakdown: [],
        articles: [{ law: "中华人民共和国劳动合同法", article: "第八十七条", quote: "", role: "basis" }],
        status: "estimated",
        note: "",
      },
    ],
    jurisdiction: {
      region: "",
      contract_performance_place: "",
      employer_location: "",
      chosen: "",
      articles: [],
      note: "",
    },
    documents: [],
    audit: [],
    created_at: "2026-12-26T10:00:00",
    updated_at: "2026-12-26T10:00:00",
    notes: "",
  };
}

test("填事实 → 生成仲裁申请书 → 复制与下载", async ({ page }) => {
  let analyzeBody: Record<string, unknown> = {};
  const documentCalls: Array<Record<string, unknown>> = [];

  // 列表（首屏）
  await page.route(/\/api\/cases(\?.*)?$/, async (route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ cases: [] }) });
  });

  // 分析：记录请求体，返回一个违法解除、2N=48000 的案件
  await page.route(/\/api\/cases\/analyze$/, async (route) => {
    analyzeBody = route.request().postDataJSON() as Record<string, unknown>;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        case: caseRecord(),
        matched_issues: ["illegal_termination"],
        missing_facts: [],
        warnings: [],
        next_questions: [],
        saved: { case_id: CASE_ID, version: 1, created: true, updated_at: "2026-12-26 10:00" },
      }),
    });
  });

  await page.route(/\/api\/cases\/[^/]+\/strategy$/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        case_id: CASE_ID,
        title: "公司无正当理由将我辞退",
        headline: "按违法解除主张 2N",
        claim_plan: { primary: [], alternates: [], total_primary: 48000, total_alternates: 0, notes: [] },
        risk: { level: "高", score: 60, factors: [], actions: [], evidence_gaps: [] },
        settlement: { low: 40000, high: 48000, basis: "" },
      }),
    });
  });

  await page.route(/\/api\/cases\/[^/]+\/versions$/, async (route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ versions: [] }) });
  });

  // 生成文书：precheck 只返回追问，正式请求返回文书
  await page.route(/\/api\/cases\/[^/]+\/documents$/, async (route) => {
    const body = route.request().postDataJSON() as Record<string, unknown>;
    documentCalls.push(body);
    if (body.precheck) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ document: null, saved: null, clarify: null }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        document: {
          document_id: "doc_e2e",
          doc_type: "arbitration_application",
          title: "劳动人事争议仲裁申请书｜公司无正当理由将我辞退",
          content: DOC_CONTENT,
          citations: [],
          version: 1,
          status: "draft",
          created_at: "2026-12-26 10:00",
          notes: "事实表述：模板（模型不可用，已自动降级）。",
        },
        saved: { case_id: CASE_ID, version: 2, created: false, updated_at: "2026-12-26 10:00" },
        clarify: null,
      }),
    });
  });

  // 导出：附件形式，文件名带日期与情形
  const filename = `劳动人事争议仲裁申请书｜公司无正当理由将我辞退_${DATE_TAG}_违法解除.md`;
  await page.route(/\/api\/cases\/[^/]+\/documents\/[^/]+\/export\?format=md$/, async (route) => {
    await route.fulfill({
      status: 200,
      headers: {
        "content-type": "text/markdown; charset=utf-8",
        "content-disposition": `attachment; filename*=UTF-8''${encodeURIComponent(filename)}`,
      },
      body: DOC_CONTENT,
    });
  });

  await page.goto("/cases");

  await page.getByLabel("月薪（元）").fill("8000");
  await page.getByLabel("工作年限（年）").fill("3");
  await page.getByLabel("解除情形").selectOption("illegal");
  await page.getByRole("button", { name: "分析并保存" }).click();

  // 表单字段确实变成了后端要的事实与焦点
  await expect(page.getByRole("heading", { name: "公司无正当理由将我辞退" })).toBeVisible();
  const sentFacts = (analyzeBody.facts ?? {}) as Record<string, unknown>;
  expect(sentFacts.monthly_wage).toBe(8000);
  expect(sentFacts.work_years).toBe(3);
  expect(String(sentFacts.termination_reason)).toContain("无正当理由");
  expect(analyzeBody.issue_keys).toEqual(["illegal_termination"]);

  // 生成文书：先 precheck（不落库），再正式生成
  await page.getByRole("button", { name: "生成文书" }).click();
  await expect(page.getByText("48,000").first()).toBeVisible();
  await expect(page.getByText(/第八十七条/).first()).toBeVisible();
  expect(documentCalls[0]?.precheck).toBe(true);
  expect(documentCalls.some((c) => c.precheck === false && c.polish === true)).toBe(true);

  // 下载 Markdown，文件名含日期与情形
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("link", { name: "下载 Markdown" }).click();
  const download = await downloadPromise;
  const suggested = download.suggestedFilename();
  expect(suggested).toContain(DATE_TAG);
  expect(suggested).toContain("违法解除");
  expect(suggested.endsWith(".md")).toBe(true);
});
