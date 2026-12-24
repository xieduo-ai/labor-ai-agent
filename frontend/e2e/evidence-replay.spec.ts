import { expect, test } from "@playwright/test";

/**
 * 证据条 + 分析回放 的端到端验证。
 *
 * 两件事各一条：
 *   1. Agent 回答后，证据条上的数字必须来自 done 事件（引用核验 1/1、计划 3/3、工具 1 个），
 *      点「保存并回放」后能打开回放面板、播放、快进，并且明确标注「回放模式，非实时」；
 *   2. 没有可核验数据时，证据条要优雅省略对应项（不显示 0/0），而不是渲染一排空数字。
 *
 * 全部用 page.route 打桩，不依赖真实模型与 API Key（与 review/agent/fuse 三条用例口径一致）。
 */

function sse(frames: Array<[string, unknown]>): string {
  return frames
    .map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`)
    .join("");
}

const FACT_AUDIT = {
  slots: {},
  known: ["月薪", "工作年限"],
  claims: ["illegal"],
  claim_labels: ["违法解除"],
  required: [],
  missing: [],
  missing_labels: [],
  complete: true,
  turns: 1,
  carried_from_history: [],
};

const REPLAY_EVENTS = [
  ["domain", { in_domain: true, topic: "", notice: "" }],
  ["facts", FACT_AUDIT],
  ["plan", { goal: "核实解除情形并计算赔偿", steps: ["检索条文", "计算 2N", "汇总答复"] }],
  ["step", { kind: "tool_call", tool: "search_law", label: "检索法条", args: { query: "违法解除" } }],
  [
    "step",
    {
      kind: "tool_result",
      tool: "search_law",
      label: "检索法条",
      detail: "命中 1 条",
      result: { count: 1, articles: [{ law: "劳动合同法", article: "第八十七条" }] },
    },
  ],
  ["token", { text: "一、核心结论\n按违法解除计算 2N。" }],
  ["token", { text: "二、法律分析\n依据《劳动合同法》第八十七条。" }],
  [
    "done",
    {
      tools_used: ["search_law"],
      rounds: 1,
      in_domain: true,
      citation_audit: { total: 1, verified: 1, unverified: [], whitelist: ["第八十七条"] },
      plan_audit: { planned: 3, covered: 3, uncovered: [], missing_tools: [], complete: true },
      fact_audit: FACT_AUDIT,
      fact_blocks: 0,
      repaired: false,
      repair_reasons: [],
      guard_audit: { hits: 0, rules: {}, details: [], notice: "AI 生成，不构成法律意见" },
    },
  ],
].map(([event, data]) => ({ event, ...(data as Record<string, unknown>) }));

test("证据条显示真实核验数字，保存后可回放（暂停/快进/非实时标注）", async ({ page }) => {
  await page.route("**/api/agent/stream", async (route) => {
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: sse([
        ["domain", { in_domain: true, topic: "", notice: "", confidence: "keyword" }],
        ["facts", FACT_AUDIT],
        ["plan", { goal: "核实解除情形并计算赔偿", steps: ["检索条文", "计算 2N", "汇总答复"] }],
        ["step", { kind: "tool_call", tool: "search_law", label: "检索法条", args: { query: "违法解除" } }],
        [
          "step",
          {
            kind: "tool_result",
            tool: "search_law",
            label: "检索法条",
            detail: "命中 1 条",
            result: { count: 1, articles: [{ law: "劳动合同法", article: "第八十七条" }] },
          },
        ],
        ["token", { text: "一、核心结论\n按违法解除计算 2N，应支付赔偿金 48000 元。" }],
        [
          "done",
          {
            tools_used: ["search_law"],
            rounds: 1,
            in_domain: true,
            citation_audit: { total: 1, verified: 1, unverified: [], whitelist: ["第八十七条"] },
            plan_audit: { planned: 3, covered: 3, uncovered: [], missing_tools: [], complete: true },
            fact_audit: FACT_AUDIT,
            fact_blocks: 0,
            repaired: false,
            repair_reasons: [],
            guard_audit: { hits: 0, rules: {}, details: [], notice: "AI 生成，不构成法律意见" },
          },
        ],
      ]),
    });
  });

  // 回放接口打桩：save 落一次，列表给一条，详情给事件流
  await page.route("**/api/replay/**", async (route) => {
    const url = route.request().url();
    if (route.request().method() === "POST" && url.includes("/api/replay/save")) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ id: "agent-e2e-1", event_count: REPLAY_EVENTS.length, created_at: "2026-12-24T10:00:00" }),
      });
      return;
    }
    if (url.includes("/api/replay/runs/agent-e2e-1")) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: "agent-e2e-1",
          kind: "agent",
          label: "一次助手分析",
          created_at: "2026-12-24T10:00:00",
          events: REPLAY_EVENTS,
          summary: {},
        }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        runs: [
          {
            id: "agent-e2e-1",
            kind: "agent",
            label: "一次助手分析",
            created_at: "2026-12-24T10:00:00",
            event_count: REPLAY_EVENTS.length,
          },
        ],
      }),
    });
  });

  await page.goto("/agent");
  await page.getByPlaceholder(/输入需求/).fill("我在公司干了3年，月薪8000，昨天突然被辞退，能拿多少钱？");
  await page.getByRole("button", { name: "发送" }).click();

  await expect(page.getByText(/按违法解除计算 2N/).first()).toBeVisible();

  // 证据条：数字必须来自 done 事件
  const bar = page.getByTestId("evidence-bar");
  await expect(bar).toBeVisible();
  await expect(bar.getByTestId("evidence-citation")).toContainText("1/1");
  await expect(bar.getByTestId("evidence-plan")).toContainText("3/3");
  await expect(bar.getByTestId("evidence-tools")).toContainText("1 个");
  await expect(bar.getByTestId("evidence-guard")).toContainText("0 处");

  // 保存并回放
  await page.getByTestId("save-replay").click();
  const panel = page.getByTestId("replay-panel");
  await expect(panel).toBeVisible();
  await expect(panel.getByText("回放模式，非实时")).toBeVisible();
  await expect(panel.getByText("领域前置判定")).toBeVisible();

  // 播放 → 快进：游标必须前进
  const current = panel.getByTestId("replay-current");
  const first = await current.innerText();
  await panel.getByTestId("replay-play").click();
  await expect
    .poll(async () => (await current.innerText()) !== first, { timeout: 5000 })
    .toBeTruthy();
  await panel.getByRole("button", { name: "快进一步" }).click();
  await expect(current).toContainText(/./);
});

/**
 * 回放入口打桩：记录 save 请求体（用来断言 kind），列表与详情给固定数据。
 * 三个页面（/agent、/review、/fuse）共用同一套后端接口，口径一致。
 */
async function stubReplay(page: import("@playwright/test").Page, kind: string, id: string) {
  const captured: { kind?: string; label?: string; events?: unknown[] } = {};
  await page.route("**/api/replay/**", async (route) => {
    const url = route.request().url();
    if (route.request().method() === "POST" && url.includes("/api/replay/save")) {
      Object.assign(captured, JSON.parse(route.request().postData() ?? "{}"));
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ id, event_count: 3, created_at: "2026-12-24T10:00:00" }),
      });
      return;
    }
    if (url.includes(`/api/replay/runs/${id}`)) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id,
          kind,
          label: "E2E 回放",
          created_at: "2026-12-24T10:00:00",
          events: [{ event: "start", total: 1 }],
          summary: {},
        }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        runs: [{ id, kind, label: "E2E 回放", created_at: "2026-12-24T10:00:00", event_count: 1 }],
      }),
    });
  });
  return captured;
}

test("合同审查页保存本次事件流为 review 回放，保存后出现在回放列表", async ({ page }) => {
  const captured = await stubReplay(page, "review", "review-e2e-1");

  await page.route("**/api/review", async (route) => {
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: sse([
        ["meta", { clauses: 1, clause_index: [{ seq: 1, label: "第二条", text: "试用期6个月。" }] }],
        [
          "clause",
          {
            index: 1,
            total: 1,
            items: [
              {
                clause: "试用期6个月。",
                clause_label: "第二条",
                seq: 1,
                issue: "试用期超期（E2E 回放用例）",
                risk_level: "高",
                risk_type: "试用期",
                suggestion: "按合同期限重新约定试用期。",
                insufficient_basis: false,
                legal_basis: [
                  { law: "劳动合同法", article: "第十九条", quote: "…", exists: true, quote_ok: true },
                ],
                consequence: "超期部分按已履行期限支付赔偿金",
              },
            ],
          },
        ],
        [
          "done",
          {
            summary: {
              clauses: 1,
              failed: 0,
              issues: 1,
              high: 1,
              mid: 0,
              low: 0,
              insufficient_basis: 0,
              citation_valid_rate: 1,
              quote_match_rate: 1,
            },
          },
        ],
      ]),
    });
  });

  await page.goto("/review");
  await page.locator('input[type="file"]').first().setInputFiles({
    name: "合同-回放.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("第一条 本合同为固定期限劳动合同。\n第二条 试用期6个月。", "utf-8"),
  });

  await expect(page.getByText(/E2E 回放用例/).first()).toBeVisible();
  await page.getByTestId("save-replay").click();

  const panel = page.getByTestId("replay-panel");
  await expect(panel).toBeVisible();
  await expect(panel.getByText("回放模式，非实时")).toBeVisible();
  await expect(panel.getByTestId("replay-run-item").first()).toBeVisible();
  // 保存的类型是 review，不是借用 agent 通道
  expect(captured.kind).toBe("review");
});

test("多源核对页保存本次事件流为 fuse 回放，保存后出现在回放列表", async ({ page }) => {
  const captured = await stubReplay(page, "fuse", "fuse-e2e-1");

  const TABLE = {
    sources: [
      {
        id: "src-1",
        kind: "audio",
        kind_label: "语音",
        label: "语音转写",
        timepoint: null,
        chars: 20,
        ok: true,
        dropped: false,
      },
    ],
    slots: [
      {
        key: "monthly_wage",
        label: "月薪",
        status: "single",
        value: 8000,
        display: "8000 元/月",
        candidates: [
          {
            source_id: "src-1",
            source_label: "语音转写",
            kind: "audio",
            kind_label: "语音",
            timepoint: null,
            quote: "我月薪是8000元",
            value: 8000,
            display: "8000 元/月",
            confidence: 0.9,
          },
        ],
        groups: 1,
      },
    ],
    conflicts: [],
    summary: { sources: 1, dropped: 0, slots: 1, agreed: 0, conflicts: 0, missing: 0 },
    open_conflicts: 0,
  };

  await page.route("**/api/fuse/stream", async (route) => {
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: sse([
        ["start", { total: 1, files: 0, transcripts: 1 }],
        ["source_start", { index: 1, total: 1, kind: "audio", label: "语音转写", timepoint: null }],
        ["source_done", { index: 1, label: "语音转写", chars: 20, slots: ["monthly_wage"], ms: 0 }],
        ["facts", { table: TABLE }],
        ["done", { summary: TABLE.summary, degraded: false, ms: 10 }],
      ]),
    });
  });

  await page.goto("/fuse");
  await page.getByPlaceholder(/点麦克风说出关键事实/).fill("我月薪是8000元");
  await page.getByTestId("fuse-submit").click();

  await expect(page.getByTestId("fuse-table")).toBeVisible();
  await page.getByTestId("save-replay").click();

  const panel = page.getByTestId("replay-panel");
  await expect(panel).toBeVisible();
  await expect(panel.getByText("回放模式，非实时")).toBeVisible();
  await expect(panel.getByTestId("replay-run-item").first()).toBeVisible();
  expect(captured.kind).toBe("fuse");
});

test("证据条在缺少核验数据时省略对应项，不显示 0/0", async ({ page }) => {
  await page.route("**/api/review", async (route) => {
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: sse([
        [
          "meta",
          { clauses: 1, clause_index: [{ seq: 1, label: "第二条", text: "试用期6个月。" }] },
        ],
        [
          "clause",
          {
            index: 1,
            total: 1,
            items: [
              {
                clause: "试用期6个月。",
                clause_label: "第二条",
                seq: 1,
                issue: "试用期约定缺少合同期限依据（E2E 省略项断言）",
                risk_level: "中",
                risk_type: "试用期",
                suggestion: "补充合同期限后再定试用期。",
                insufficient_basis: true,
                legal_basis: [],
                consequence: "依据不足时不强行给条号",
              },
            ],
          },
        ],
        [
          "done",
          {
            summary: {
              clauses: 1,
              failed: 0,
              issues: 1,
              high: 0,
              mid: 1,
              low: 0,
              insufficient_basis: 1,
              citation_valid_rate: 0,
              quote_match_rate: null,
            },
          },
        ],
      ]),
    });
  });

  await page.goto("/review");
  await page.locator('input[type="file"]').first().setInputFiles({
    name: "合同-省略项.txt",
    mimeType: "text/plain",
    buffer: Buffer.from(
      "第一条 本合同为固定期限劳动合同。\n第二条 试用期6个月。\n第三条 双方协商一致可以解除。",
      "utf-8"
    ),
  });

  await expect(page.getByText(/试用期约定缺少合同期限依据/)).toBeVisible();
  const bar = page.getByTestId("evidence-bar");
  await expect(bar).toBeVisible();
  // 条款数是真实数据，要显示；引用核验与摘录逐字拿不到数据，必须整项省略
  await expect(bar.getByTestId("evidence-clauses")).toBeVisible();
  await expect(bar.getByTestId("evidence-citation")).toHaveCount(0);
  await expect(bar.getByTestId("evidence-quotes")).toHaveCount(0);
});
