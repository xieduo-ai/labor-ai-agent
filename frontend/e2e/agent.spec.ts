import { expect, test } from "@playwright/test";

const MODEL_ANSWER = "一、核心结论\n按违法解除计算 2N，应支付赔偿金 48000 元。";

/** 把多帧 SSE 拼成一次响应体 */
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

test("Agent 流式对话：时间线、逐字输出、引用核验、上下文已保留", async ({ page }) => {
  await page.route("**/api/agent/stream", async (route) => {
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: sse([
        ["domain", { in_domain: true, topic: "", notice: "", confidence: "keyword" }],
        ["facts", FACT_AUDIT],
        [
          "plan",
          { goal: "核实解除情形并计算赔偿", steps: ["检索违法解除条文", "计算 2N 赔偿", "汇总答复"] },
        ],
        [
          "step",
          { kind: "tool_call", tool: "search_law", label: "检索法条", args: { query: "违法解除赔偿" } },
        ],
        [
          "step",
          {
            kind: "tool_result",
            tool: "search_law",
            label: "检索法条",
            detail: "命中 1 条",
            result: {
              count: 1,
              articles: [
                {
                  law: "劳动合同法",
                  article: "第八十七条",
                  text: "用人单位违反本法规定解除或者终止劳动合同的，应当依照本法第四十七条规定的经济补偿标准的二倍向劳动者支付赔偿金。",
                },
              ],
            },
          },
        ],
        ["token", { text: "一、核心结论\n" }],
        ["token", { text: "按违法解除计算 2N，应支付赔偿金 48000 元。" }],
        [
          "done",
          {
            tools_used: ["search_law"],
            rounds: 1,
            in_domain: true,
            citation_audit: { total: 1, verified: 1, unverified: [], whitelist: ["第八十七条"] },
            plan_audit: {
              planned: 3,
              covered: 3,
              uncovered: [],
              missing_tools: [],
              complete: true,
            },
            fact_audit: FACT_AUDIT,
            fact_blocks: 0,
            repaired: false,
            repair_reasons: [],
            // 生成期约束审计：闭集工具 + 短语级抑制（等效实现）
            generation_audit: {
              mode: "closed_set_tool+phrase_suppress",
              constraint: "equivalent",
              allowed_articles: ["第八十七条"],
              suppressed_articles: 0,
              suppressed_amounts: 0,
              posthoc_article_rewrites: 0,
              posthoc_amount_rewrites: 0,
            },
            // 多路径一致度：EvidenceBar 应展示百分比与路数
            uncertainty: {
              agreement: 0.82,
              paths: 3,
              decision: "ok",
              thresholds: { caution: 0.6, refuse: 0.15 },
            },
            clarify: null,
          },
        ],
      ]),
    });
  });

  await page.goto("/agent");
  await page.getByPlaceholder(/输入需求/).fill("我在公司干了3年，月薪8000，昨天突然被辞退，能拿多少钱？");
  await page.getByRole("button", { name: "发送" }).click();

  // 逐字输出拼成的最终回答
  await expect(page.getByText(MODEL_ANSWER.split("\n")[1]).first()).toBeVisible();
  // 四阶段思考时间线
  await expect(page.getByText("Agent 思考时间线").first()).toBeVisible();
  // 引用核验：所有条号都落在本次检索白名单内
  await expect(page.getByText(/引用核验/).first()).toBeVisible();
  await expect(page.getByText(/全部可核验/).first()).toBeVisible();
  // 多路径一致度：来自 done.uncertainty，证据条显示百分比与路数
  await expect(page.getByText(/结论一致度/).first()).toBeVisible();
  await expect(page.getByText(/82% · 3路/).first()).toBeVisible();
  // Zustand 持久化的对话上下文计数（本轮结束后应为 1 轮）
  await expect(page.getByText(/已保留 1 轮上下文/).first()).toBeVisible();
});

test("Agent 领域外短路：给出边界说明且不渲染时间线", async ({ page }) => {
  await page.route("**/api/agent/stream", async (route) => {
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: sse([
        [
          "domain",
          {
            in_domain: false,
            topic: "房屋租赁",
            notice: "这个问题看起来属于「房屋租赁」，不在劳动关系领域内。",
            confidence: "keyword",
          },
        ],
        ["token", { text: "这个问题不属于劳动关系领域（识别为「房屋租赁」），本助手不作劳动法框架下的分析。" }],
        [
          "done",
          {
            tools_used: [],
            rounds: 0,
            in_domain: false,
            citation_audit: null,
            plan_audit: null,
            fact_audit: null,
            fact_blocks: 0,
            repaired: false,
            repair_reasons: [],
          },
        ],
      ]),
    });
  });

  await page.goto("/agent");
  await page.getByPlaceholder(/输入需求/).fill("房东不退我押金还把锁换了，怎么办");
  await page.getByRole("button", { name: "发送" }).click();

  await expect(page.getByText("这个问题不属于劳动关系领域").first()).toBeVisible();
  await expect(page.getByText(/不调用计算\/审查工具/)).toBeVisible();
  // 领域外不应该出现工具时间线
  await expect(page.getByText("Agent 思考时间线")).toHaveCount(0);
});
