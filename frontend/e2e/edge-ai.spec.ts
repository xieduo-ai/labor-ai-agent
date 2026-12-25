/**
 * 端侧推理页的失败路径：模型下载不通时必须给人话 + 重试，不能出现浏览器原文。
 * 用 route.abort 模拟 hf-mirror 不可达（等价于用户截图里的 Failed to fetch）。
 */
import { expect, test } from "@playwright/test";

test("/edge-ai 模型下载失败：显示人话与重试按钮，不出现 Failed to fetch", async ({ page }) => {
  // 模型走同源代理 /api/model-proxy，把这条链路掐断等价于镜像不可达
  await page.route("**/api/model-proxy/**", (route) => route.abort("failed"));

  await page.goto("/edge-ai");
  await page.getByPlaceholder("例：老板口头辞退我，怎么办？").fill("老板口头辞退我，有赔偿吗");
  await page.getByRole("button", { name: "浏览器本地推理" }).click();

  const box = page.getByTestId("edge-error");
  await expect(box).toBeVisible({ timeout: 60_000 });
  await expect(box).toContainText("模型下载失败");
  await expect(box.getByRole("button", { name: "重试" })).toBeVisible();
  await expect(page.locator("body")).not.toContainText("Failed to fetch");
});
