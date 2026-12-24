import { expect, test } from "@playwright/test";

const ISSUE = "试用期期限超过法定上限（E2E 断言用）";

function sse(frames: Array<[string, unknown]>): string {
  return frames
    .map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`)
    .join("");
}

test("合同审查上传：逐条流式渲染风险与法条依据", async ({ page }) => {
  await page.route("**/api/review", async (route) => {
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: sse([
        [
          "meta",
          {
            clauses: 1,
            clause_index: [{ seq: 1, label: "第二条", text: "试用期6个月，试用期工资2000元。" }],
          },
        ],
        [
          "clause",
          {
            index: 1,
            total: 1,
            items: [
              {
                clause: "试用期6个月，试用期工资2000元。",
                clause_label: "第二条",
                seq: 1,
                issue: ISSUE,
                risk_level: "高",
                risk_type: "试用期",
                suggestion: "按合同期限重新约定试用期，最长不超过法定期限。",
                insufficient_basis: false,
                legal_basis: [
                  {
                    law: "劳动合同法",
                    article: "第十九条",
                    quote: "三年以上固定期限和无固定期限的劳动合同，试用期不得超过六个月。",
                    exists: true,
                    quote_ok: true,
                  },
                ],
                consequence: "超期部分按已履行超过法定试用期的期间支付赔偿金",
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

  // 走「上传文件」通道：非图片文件由前端路由到 /api/review
  await page.locator('input[type="file"]').first().setInputFiles({
    name: "合同-测试.txt",
    mimeType: "text/plain",
    buffer: Buffer.from(
      "第一条 本合同为固定期限劳动合同。\n第二条 试用期6个月，试用期工资2000元。\n第三条 双方协商一致可以解除。",
      "utf-8"
    ),
  });

  await expect(page.getByText(ISSUE)).toBeVisible();
  await expect(page.getByText(/第十九条/).first()).toBeVisible();
});
