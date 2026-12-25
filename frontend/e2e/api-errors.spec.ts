/**
 * 取数失败时的呈现：界面上只能是「人话 + 重试」，不能出现浏览器原文。
 * 模拟 fetch 直接 reject（等价于容器重启期间的网络中断）。
 */
import { expect, test } from "@playwright/test";

test("/compare 网络中断：显示可读提示与重试按钮，不出现 Failed to fetch", async ({ page }) => {
  await page.route("**/api/calc", (route) => route.abort("failed"));

  await page.goto("/compare");

  const box = page.getByTestId("compare-error");
  await expect(box).toBeVisible();
  await expect(box).toContainText("暂时连不上服务");
  await expect(box.getByRole("button", { name: "重试" })).toBeVisible();
  await expect(page.locator("body")).not.toContainText("Failed to fetch");

  // 重试按钮真的会重新打请求，不是摆设
  let hits = 0;
  await page.route("**/api/calc", async (route) => {
    hits += 1;
    await route.abort("failed");
  });
  await box.getByRole("button", { name: "重试" }).click();
  await expect.poll(() => hits).toBeGreaterThan(0);
  await expect(box).toContainText("暂时连不上服务");
});

test("/worker/calculator 网络中断：显示人话与重试按钮，不白屏", async ({ page }) => {
  await page.route("**/api/calc", (route) => route.abort("failed"));

  await page.goto("/worker/calculator");
  await page.getByPlaceholder("例如 8000").fill("8000");
  await page.getByPlaceholder("例如 3.5").fill("3");
  await page.getByRole("button", { name: "计算", exact: true }).click();

  const box = page.getByTestId("calc-error");
  await expect(box).toBeVisible();
  await expect(box).toContainText("暂时连不上服务");
  await expect(box.getByRole("button", { name: "重试" })).toBeVisible();
  await expect(page.locator("body")).not.toContainText("Failed to fetch");
  // 页面本身还在，没有崩到错误边界
  await expect(page.getByRole("heading", { name: /赔偿金计算器/ })).toBeVisible();
});
