import { expect, test } from "@playwright/test";

test("赔偿金计算器：调用确定性接口并展示金额", async ({ page }) => {
  let requestBody = "";

  await page.route("**/api/calc", async (route) => {
    requestBody = route.request().postData() ?? "";
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        scenario: "illegal",
        label: "违法解除赔偿金（2N）",
        amount: 48000,
        formula: "8000 × 3 年 × 2 = 48000",
        n_months: 3,
        capped: false,
        // 页面会遍历 breakdown 渲染明细表，缺这个字段会直接崩到错误边界
        breakdown: [
          { label: "月平均工资", value: "8000 元", law: "劳动合同法第 47 条" },
          { label: "工作年限折算", value: "3 年", law: "劳动合同法第 47 条" },
          { label: "赔偿金倍数", value: "2 倍（违法解除）", law: "劳动合同法第 87 条" },
        ],
        note: "按离职前 12 个月平均工资计算",
      }),
    });
  });

  await page.goto("/worker/calculator");
  await expect(page.getByRole("heading", { name: /赔偿金计算器/ })).toBeVisible();

  await page.getByPlaceholder("例如 8000").fill("8000");
  await page.getByPlaceholder("例如 3.5").fill("3");
  await page.getByRole("button", { name: "计算", exact: true }).click();

  // 金额展示（toLocaleString 或原值都要能命中）
  await expect(page.getByText(/48,?000/).first()).toBeVisible();
  // 请求确实带上了用户填的参数，而不是前端自己算
  expect(requestBody).toContain("8000");
  expect(requestBody).toContain("3");
});

test("计算器对残缺响应降级展示：缺 breakdown / note 不白屏", async ({ page }) => {
  await page.route("**/api/calc", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      // 故意只返回最小字段：没有 breakdown / note / formula（模拟旧后端或网关截断）
      body: JSON.stringify({ scenario: "illegal", label: "违法解除赔偿金（2N）", amount: 48000 }),
    });
  });

  await page.goto("/worker/calculator");
  await page.getByPlaceholder("例如 8000").fill("8000");
  await page.getByPlaceholder("例如 3.5").fill("3");
  await page.getByRole("button", { name: "计算", exact: true }).click();

  // 页面必须留在计算器上并展示金额，而不是崩到错误边界
  await expect(page.getByRole("heading", { name: /赔偿金计算器/ })).toBeVisible();
  const result = page.getByTestId("calc-result");
  await expect(result).toBeVisible();
  await expect(result).toContainText(/48,?000/);
  // 明细表整块省略，并给一句可读的降级说明
  await expect(page.getByTestId("calc-breakdown")).toHaveCount(0);
  await expect(page.getByText(/接口未返回计算明细/)).toBeVisible();
});

test("三结论对照 → 计算器深链：三项预填并自动复算出 48,000", async ({ page }) => {
  const calcBodies: Array<Record<string, unknown>> = [];

  await page.route("**/api/calc", async (route) => {
    const req = JSON.parse(route.request().postData() ?? "{}") as Record<string, unknown>;
    calcBodies.push(req);
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        scenario: req.scenario,
        label: "违法解除赔偿金（2N）",
        amount: 48000,
        formula: "8000 × 3 年 × 2 = 48000",
        n_months: 3,
        multiplier: 2,
        extra_months: 0,
        monthly_wage: req.monthly_wage,
        capped: false,
        breakdown: [],
        note: "",
      }),
    });
  });

  await page.goto("/compare");
  // 等对照页自己那三张卡出数（它也会打 /api/calc），再清空记录，只看点链接之后发的那次
  await expect(page.getByText("¥ 48,000").first()).toBeVisible();
  calcBodies.length = 0;

  await page.getByTestId("compare-detail-illegal").click();
  await expect(page).toHaveURL(/\/worker\/calculator\/?\?.*scenario=illegal/);

  // 三个输入框（月薪 / 工龄 / 情形）都已按对照页的事实预填
  await expect(page.getByPlaceholder("例如 8000")).toHaveValue("8000");
  await expect(page.getByPlaceholder("例如 3.5")).toHaveValue("3");
  await expect(page.getByRole("radio", { name: /^违法解除 \/ 终止/ })).toBeChecked();
  // 没有点「计算」，进入即出结果，且金额与对照页一致
  await expect(page.getByTestId("calc-result")).toContainText(/48,?000/);
  await expect(page.getByTestId("calc-from-compare")).toBeVisible();
  // 请求确实由前端带上参数发出，不是前端自己算的
  expect(calcBodies).toContainEqual(
    expect.objectContaining({ monthly_wage: 8000, work_years: 3, scenario: "illegal", advance_notice: false })
  );
});
