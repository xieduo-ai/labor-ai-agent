/**
 * API_BASE 运行时判定：线上绝不能把请求打到访客本机的 8000 端口。
 *
 * 事故背景：静态导出构建时没注入 NEXT_PUBLIC_API_BASE，旧写法
 * `?? "http://localhost:8000"` 把这个默认值烤进 chunk，线上浏览器全部
 * `Failed to fetch`。现在改成运行时判定，这里对判定函数做真断言。
 */
import { expect, test } from "@playwright/test";
import { getApiBase, resolveApiBase } from "../lib/api";

function withoutInjectedEnv<T>(fn: () => T): T {
  const saved = process.env.NEXT_PUBLIC_API_BASE;
  delete process.env.NEXT_PUBLIC_API_BASE;
  try {
    return fn();
  } finally {
    if (saved !== undefined) process.env.NEXT_PUBLIC_API_BASE = saved;
  }
}

test("非 localhost 主机名：API_BASE 为空串，请求走同源相对路径", () => {
  withoutInjectedEnv(() => {
    expect(resolveApiBase("mingqi-75a2b.containers.snapdeploy.app")).toBe("");
    // 空 base 拼出来的就是相对路径，不会打向访客本机
    expect(`${resolveApiBase("mingqi-75a2b.containers.snapdeploy.app")}/api/calc`).toBe("/api/calc");
    // SSR / 静态导出期没有 window，也必须返回空串而不是 localhost
    expect(resolveApiBase(null)).toBe("");
  });
});

test("localhost / 127.0.0.1：仍回落本地后端 8000", () => {
  withoutInjectedEnv(() => {
    expect(resolveApiBase("localhost")).toBe("http://localhost:8000");
    expect(resolveApiBase("127.0.0.1")).toBe("http://localhost:8000");
  });
});

test("显式注入优先（含显式空串 = 同源）", () => {
  const saved = process.env.NEXT_PUBLIC_API_BASE;
  try {
    process.env.NEXT_PUBLIC_API_BASE = "https://api.example.com/";
    expect(resolveApiBase("localhost")).toBe("https://api.example.com");
    process.env.NEXT_PUBLIC_API_BASE = "";
    expect(resolveApiBase("localhost")).toBe("");
  } finally {
    if (saved === undefined) delete process.env.NEXT_PUBLIC_API_BASE;
    else process.env.NEXT_PUBLIC_API_BASE = saved;
  }
});

test("getApiBase 允许被直接读取，且返回值与 resolveApiBase 一致", () => {
  expect(getApiBase()).toBe(resolveApiBase());
});
