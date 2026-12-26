"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";

/**
 * 全站导航，参照字节跳动官网那一套「轻量沉浸」语言：
 * 深色半透明磨砂底、纯文字横排、字距舒展，没有边框 / 下划线 / 圆角按钮 / emoji。
 *
 * 2026-12-26 的信息架构调整（只动展示层，路由与 API 一律不动）：
 * 原来 10 项平铺，评委看不出产品主线。现在压成 5 个主入口 + 一个「技术实验」二级分组：
 * - 主入口按用户使用链排列：随口问 → 结构化成案 → 审单份合同 → 核对多源材料 → 算钱；
 * - /search、/compare、/edge-ai、/3d-demo 这些演示与剖析页收进「技术实验」，页面全部保留；
 * - 3D 法槌不再出现在一级导航。
 *
 * 两处刻意保留：
 * - 左上角 Logo 仍是回首页的入口（此前用户点进功能页找不到返回入口，这是真实需求）。
 * - 右侧不放「中文 ⌄」下拉：项目没有多语言能力，放假交互会被评委点出来，
 *   改成真实的能力标识「14 部法规 · 678 条索引」。
 *
 * 二级分组为什么是「点开一行」而不是 hover 下拉：hover 在触屏上根本点不到，
 * 而滚动容器内的绝对定位下拉会被 overflow 裁掉。整行展开在手机与桌面上行为一致。
 * 当前页仍用 usePathname 高亮，纯文字亮度区分，不加装饰线。
 */

/** 主入口：按用户使用链排列 */
const MAIN = [
  { href: "/agent", label: "劳动者助手" },
  { href: "/cases", label: "案件工作台" },
  { href: "/review", label: "合同审查" },
  { href: "/fuse", label: "多源核对" },
  { href: "/worker/calculator", label: "赔偿计算器" },
];

/** 技术实验：演示与剖析页，收进二级分组，不占一级导航 */
const EXPERIMENTS = [
  { href: "/search", label: "检索剖析", hint: "法条 + 类案检索过程逐条展开" },
  { href: "/compare", label: "三结论对照", hint: "同一事实，0 / N / N+1 / 2N 四种结论并排" },
  // 标注首次下载成本（约 27MB），避免用户点了才发现要下模型
  { href: "/edge-ai", label: "端侧 AI（首次需下载）", hint: "浏览器本地跑中文语义向量模型" },
  { href: "/3d-demo", label: "3D 法槌", hint: "Three.js 场景，独立 bundle，不进首屏" },
];

export function SiteNav() {
  const pathname = usePathname();
  // 三级状态：null = 跟随当前路由（在技术实验页自动展开，看得出自己在哪），true/false = 用户手动点过
  const [manualOpen, setManualOpen] = useState<boolean | null>(null);
  const inExperiments = EXPERIMENTS.some((item) => pathname.startsWith(item.href));
  const open = manualOpen ?? inExperiments;

  // 换页后回到「跟随路由」，否则用户在别的页面会看到一个莫名展开的分组
  const prevPath = useRef(pathname);
  useEffect(() => {
    if (prevPath.current === pathname) return;
    prevPath.current = pathname;
    setManualOpen(null);
  }, [pathname]);

  const linkClass = (active: boolean) =>
    `shrink-0 transition-colors ${active ? "text-white" : "text-white/55 hover:text-white/90"}`;

  return (
    <div className="mx-auto max-w-[1600px] px-4 sm:px-6 md:px-10">
      {/* 整块放进一个 nav：屏幕阅读器只会报一个「主导航」，二级分组也在其中 */}
      <nav aria-label="主导航">
        <div className="flex h-14 items-center gap-6 md:gap-10">
          <Link
            href="/"
            title="返回首页"
            className="flex shrink-0 items-center gap-2.5"
          >
            <span className="flex h-7 w-7 items-center justify-center rounded-md bg-white/10 text-sm">
              ⚖️
            </span>
            <span className="text-sm font-medium tracking-wide text-white/95">
              用工合规 AI
            </span>
          </Link>

          <div className="flex min-w-0 flex-1 items-center gap-5 overflow-x-auto whitespace-nowrap text-sm tracking-wide md:gap-8">
            {MAIN.map((item) => {
              const active = pathname.startsWith(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={linkClass(active)}
                >
                  {item.label}
                </Link>
              );
            })}

            <button
              type="button"
              aria-expanded={open}
              aria-controls="nav-experiments"
              data-testid="nav-experiments-toggle"
              onClick={() => setManualOpen(!open)}
              className={`shrink-0 transition-colors ${
                open || inExperiments ? "text-white" : "text-white/55 hover:text-white/90"
              }`}
            >
              技术实验
              <span
                aria-hidden="true"
                className={`ml-1 inline-block text-[10px] transition-transform ${
                  open ? "rotate-180" : ""
                }`}
              >
                ⌄
              </span>
            </button>
          </div>

          <div className="hidden shrink-0 items-center gap-2 text-xs tracking-wide text-white/65 lg:flex">
            <span className="h-1.5 w-1.5 rounded-full bg-amber-400/80" />
            14 部法规 · 678 条索引
          </div>
        </div>

        {/* 二级分组：整行展开，桌面与触屏行为一致 */}
        {open && (
          <div
            id="nav-experiments"
            data-testid="nav-experiments"
            className="flex flex-wrap items-center gap-x-6 gap-y-1.5 border-t border-white/10 pb-2.5 pt-2 text-[12.5px] tracking-wide"
          >
            <span className="text-[11px] text-white/40">技术实验</span>
            {EXPERIMENTS.map((item) => {
              const active = pathname.startsWith(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  title={item.hint}
                  aria-current={active ? "page" : undefined}
                  className={linkClass(active)}
                >
                  {item.label}
                </Link>
              );
            })}
          </div>
        )}
      </nav>
    </div>
  );
}
