import { defineConfig, devices } from "@playwright/test";

/**
 * E2E 配置。
 *
 * 不下载 Playwright 自带 Chromium，直接复用本机已安装的 Chrome（channel: "chrome"），
 * 因为比赛提交环境不一定能装浏览器二进制，而 Chrome 是评审机上的默认浏览器。
 *
 * 三个用例都把后端接口用 page.route 打了桩：
 *   合同审查上传 / Agent 流式对话 / 赔偿计算器
 * 目的是验证「前端渲染与流式解析」这条链路，而不是重复测后端（后端有
 * eval/test_api_contracts.py 等离线测试，且不需要真实 API Key）。
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  retries: 0,
  reporter: [["list"]],
  use: {
    // 必须用 localhost 而不是 127.0.0.1：Next 16 dev server 默认只允许同源访问
    // /_next/* 静态资源，用 127.0.0.1 会被判跨源从而挡住 HMR 与客户端 chunk，
    // 页面看似渲染成功但 React 不会 hydrate，交互全部失效。
    baseURL: "http://localhost:3000",
    channel: "chrome",
    trace: "retain-on-failure",
  },
  projects: [{ name: "chrome", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: "npm run dev",
    url: "http://localhost:3000",
    reuseExistingServer: true,
    timeout: 180_000,
    // 前端默认连 http://localhost:8000。E2E 里后端接口全部用 route 打桩，
    // 必须是同源请求才不会撞 CORS，所以把 API base 指到 dev server 自己。
    env: { NEXT_PUBLIC_API_BASE: "http://localhost:3000" },
  },
});
