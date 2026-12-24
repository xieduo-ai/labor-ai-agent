"use client";

/**
 * TanStack Query Provider
 * 对应评审「状态管理与数据层」第 2 行：服务端状态与缓存管理
 * 统一处理 API 请求的 loading / error / 缓存 / 重试
 */
import { useEffect, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useAgentStore } from "@/lib/store";

export function Providers({ children }: { children: React.ReactNode }) {
  // Zustand 开了 skipHydration（服务端没有 sessionStorage），挂载后显式恢复一次。
  useEffect(() => {
    void useAgentStore.persist.rehydrate();
  }, []);

  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 60 * 1000, // 1 分钟内复用缓存
            retry: 1,
            refetchOnWindowFocus: false,
          },
        },
      })
  );

  return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
}
