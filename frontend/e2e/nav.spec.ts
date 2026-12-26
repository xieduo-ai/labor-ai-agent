/**
 * 导航信息架构（2026-12-26 调整，只动展示层）：
 * 一级导航压成 5 个主入口 + 一个「技术实验」二级分组，演示页不再平铺，3D 法槌退出一级。
 * 两个断言点：
 *   ① 折叠态一级导航只有主入口，技术实验里的页面不出现；点开后四个实验页都在；
 *   ② 移动端（触屏）也能点开分组并真的跳过去——分组不能只靠 hover。
 */
import { expect, test } from "@playwright/test";

test("一级导航只留主入口，3D 法槌在技术实验分组里", async ({ page }) => {
  await page.goto("/agent");
  const nav = page.getByRole("navigation");

  for (const label of ["劳动者助手", "案件工作台", "合同审查", "多源核对", "赔偿计算器"]) {
    await expect(nav.getByRole("link", { name: label })).toBeVisible();
  }

  // 折叠态：实验页一个都不在一级导航里
  await expect(nav.getByRole("link", { name: "3D 法槌" })).toHaveCount(0);
  await expect(nav.getByTestId("nav-experiments")).toHaveCount(0);

  await page.getByTestId("nav-experiments-toggle").click();
  const group = nav.getByTestId("nav-experiments");
  await expect(group).toBeVisible();
  for (const label of ["检索剖析", "三结论对照", "端侧 AI（首次需下载）", "3D 法槌"]) {
    await expect(group.getByRole("link", { name: label })).toBeVisible();
  }
});

test("移动端能点开技术实验并跳转（不依赖 hover）", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/agent");

  await page.getByTestId("nav-experiments-toggle").click();
  await expect(page.getByTestId("nav-experiments")).toBeVisible();

  await page.getByRole("link", { name: "检索剖析" }).click();
  await expect(page).toHaveURL(/\/search\/?$/);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
});
