import { expect, test } from "@playwright/test";

import type { FuseTable } from "../lib/api";

/**
 * 多源事实融合的端到端：一次提交里同时带图片与语音文本，后端（此处打桩）
 * 返回一张带冲突的事实表，验证四件事：
 *   1. 请求确实是「多源一起提交」（multipart 里同时有 files 与 transcripts）
 *   2. 逐路进度与事实表正常渲染
 *   3. 冲突不被静默取值：界面上是「待用户确认」+ 两条原话
 *   4. 点选后写回事实表，值变成用户选中的那条
 * 另有一个降级用例：某一路识别失败时，其余来源照常出表并明确提示。
 */

// 1x1 PNG，仅用于让上传控件拿到一个合法图片
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
  "base64"
);

function sse(frames: Array<[string, unknown]>): string {
  return frames
    .map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`)
    .join("");
}

const IMAGE_SOURCE = {
  id: "src-1",
  kind: "image",
  kind_label: "图片",
  label: "工资条.jpg",
  timepoint: null,
  chars: 26,
  ok: true,
  dropped: false,
};

const AUDIO_SOURCE = {
  id: "src-2",
  kind: "audio",
  kind_label: "语音",
  label: "语音转写",
  timepoint: null,
  chars: 12,
  ok: true,
  dropped: false,
};

const WAGE_CANDIDATES = [
  {
    source_id: "src-1",
    source_label: "工资条.jpg",
    kind: "image",
    kind_label: "图片",
    timepoint: null,
    quote: "2024年5月 应发工资 6500 元",
    value: 6500,
    display: "6500 元/月",
    confidence: 0.9,
  },
  {
    source_id: "src-2",
    source_label: "语音转写",
    kind: "audio",
    kind_label: "语音",
    timepoint: null,
    quote: "我月薪是8000元",
    value: 8000,
    display: "8000 元/月",
    confidence: 0.6,
  },
];

/** 冲突未裁决：月薪 value 为 null，两条候选都在 */
function conflictTable(): FuseTable {
  return {
    sources: [IMAGE_SOURCE, AUDIO_SOURCE],
    slots: [
      {
        key: "party_role",
        label: "当事人角色",
        status: "agreed",
        value: "劳动者",
        display: "劳动者",
        chosen_source: "src-2",
        candidates: [WAGE_CANDIDATES[1]],
        groups: 1,
      },
      {
        key: "monthly_wage",
        label: "月薪",
        status: "conflict",
        value: null,
        display: null,
        candidates: WAGE_CANDIDATES,
        groups: 2,
      },
      {
        key: "start_date",
        label: "入职日期",
        status: "missing",
        value: null,
        display: null,
        candidates: [],
        groups: 0,
      },
    ],
    conflicts: [
      {
        slot: "monthly_wage",
        label: "月薪",
        values: ["6500 元/月", "8000 元/月"],
        candidates: WAGE_CANDIDATES,
      },
    ],
    summary: { sources: 2, dropped: 0, slots: 2, agreed: 1, conflicts: 1, missing: 1 },
  };
}

test("多源提交：事实表、冲突提示与确认写回", async ({ page }) => {
  let body = "";

  await page.route("**/api/fuse/stream", async (route) => {
    body = route.request().postDataBuffer()?.toString("utf8") ?? "";
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: sse([
        ["start", { total: 2, files: 1, transcripts: 1 }],
        [
          "source_start",
          { index: 1, total: 2, kind: "image", label: "工资条.jpg", timepoint: null },
        ],
        [
          "source_done",
          { index: 1, label: "工资条.jpg", chars: 26, slots: ["monthly_wage"], ms: 820 },
        ],
        ["source_start", { index: 2, total: 2, kind: "audio", label: "语音转写", timepoint: null }],
        ["source_done", { index: 2, label: "语音转写", chars: 12, slots: ["monthly_wage"], ms: 0 }],
        ["facts", { table: conflictTable() }],
        [
          "conflict",
          {
            slot: "monthly_wage",
            label: "月薪",
            values: ["6500 元/月", "8000 元/月"],
            candidates: WAGE_CANDIDATES,
          },
        ],
        ["done", { summary: conflictTable().summary, degraded: false, ms: 900 }],
      ]),
    });
  });

  await page.route("**/api/fuse/resolve", async (route) => {
    const base = conflictTable();
    const table: FuseTable = {
      ...base,
      slots: base.slots.map((slot) =>
        slot.key === "monthly_wage"
          ? {
              ...slot,
              status: "resolved",
              value: 6500,
              display: "6500 元/月",
              chosen_source: "src-1",
              rejected: [
                { source_id: "src-2", display: "8000 元/月", quote: "我月薪是8000元" },
              ],
            }
          : slot
      ),
      conflicts: [],
      summary: { ...base.summary, conflicts: 0, resolved: 1 },
    };
    await route.fulfill({
      status: 200,
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ table, applied: ["monthly_wage"], rejected: [] }),
    });
  });

  await page.goto("/fuse");

  await page.getByTestId("fuse-image-input").setInputFiles({
    name: "工资条.png",
    mimeType: "image/png",
    buffer: PNG,
  });
  await page.getByPlaceholder(/点麦克风说出关键事实/).fill("我月薪是8000元");

  await page.getByTestId("fuse-submit").click();

  // 1. 一次请求里同时带了图片与语音文本
  expect(body).toContain('name="files"');
  expect(body).toContain('name="transcripts"');
  expect(body).toContain("我月薪是8000元");

  // 2. 逐路进度与事实表
  await expect(page.getByTestId("fuse-progress")).toContainText("识别 26 字");
  await expect(page.getByTestId("fuse-table")).toBeVisible();
  await expect(page.getByTestId("fuse-table")).toContainText("多源一致");

  // 3. 冲突不静默取值
  const conflict = page.getByTestId("conflict-monthly_wage");
  await expect(conflict).toContainText("6500 元/月");
  await expect(conflict).toContainText("8000 元/月");
  await expect(conflict).toContainText("「我月薪是8000元」");
  await expect(page.getByTestId("value-monthly_wage")).toHaveCount(0);

  // 4. 点选工资条后写回
  await conflict.getByRole("button", { name: "以这条为准" }).first().click();
  await expect(page.getByTestId("value-monthly_wage")).toHaveText("6500 元/月");
  await expect(page.getByTestId("conflict-monthly_wage")).toHaveCount(0);
});

test("单路识别失败：其余来源照常出表并明确提示降级", async ({ page }) => {
  await page.route("**/api/fuse/stream", async (route) => {
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: sse([
        ["start", { total: 2, files: 2, transcripts: 0 }],
        [
          "source_start",
          { index: 1, total: 2, kind: "image", label: "工资条.jpg", timepoint: null },
        ],
        [
          "source_done",
          { index: 1, label: "工资条.jpg", chars: 26, slots: ["monthly_wage"], ms: 700 },
        ],
        [
          "source_start",
          { index: 2, total: 2, kind: "frame", label: "第 3 秒画面", timepoint: 3 },
        ],
        ["source_retry", { index: 2, label: "第 3 秒画面", attempt: 2, reason: "超时" }],
        [
          "source_error",
          {
            index: 2,
            label: "第 3 秒画面",
            degraded: true,
            message: "这一路识别失败，已跳过（其余来源继续）",
          },
        ],
        [
          "facts",
          {
            table: {
              sources: [IMAGE_SOURCE, { ...AUDIO_SOURCE, id: "src-2", kind: "frame", ok: false }],
              slots: [
                {
                  key: "monthly_wage",
                  label: "月薪",
                  status: "single",
                  value: 6500,
                  display: "6500 元/月",
                  chosen_source: "src-1",
                  candidates: [WAGE_CANDIDATES[0]],
                  groups: 1,
                },
              ],
              conflicts: [],
              summary: { sources: 1, dropped: 0, slots: 1, agreed: 1, conflicts: 0, missing: 0 },
            },
          },
        ],
        [
          "done",
          {
            summary: { sources: 1, dropped: 0, slots: 1, agreed: 1, conflicts: 0, missing: 0 },
            degraded: true,
            ms: 1500,
          },
        ],
      ]),
    });
  });

  await page.goto("/fuse");
  await page.getByTestId("fuse-image-input").setInputFiles({
    name: "工资条.png",
    mimeType: "image/png",
    buffer: PNG,
  });
  await page.getByTestId("fuse-submit").click();

  await expect(page.getByTestId("fuse-progress")).toContainText("已重试 1 次");
  await expect(page.getByTestId("fuse-progress")).toContainText("有来源处理失败");
  await expect(page.getByTestId("value-monthly_wage")).toHaveText("6500 元/月");
});
