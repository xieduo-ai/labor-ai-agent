/**
 * Zustand 全局状态：跨页面共享 + sessionStorage 持久化。
 *
 * 这里只放「必须跨页面/跨刷新保留」的两件事：
 *   1) Agent 多轮对话历史 —— /api/agent/stream 的 history 契约就是
 *      [{role:"user"|"assistant", content:string}]，后端 src/fact_slots.py 靠它做
 *      「多轮事实继承」，所以字段必须与后端一一对应，不能塞别的结构；
 *   2) 案件工作台当前选中的案件 —— /cases 刷新后能接着上次的案件看。
 *
 * 持久化用 sessionStorage（单标签页、关掉即失效），不用 localStorage：
 * 对话里常有工资、工龄、公司名，长期留在磁盘上没有必要。
 *
 * SSR 说明：Next.js 会先在服务端渲染一次，sessionStorage 在服务端不存在，
 * 因此开启 skipHydration，由客户端挂载后显式 rehydrate()，避免 hydration 不一致。
 */
import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";

/** 与后端 AgentRequest.history 完全一致的最小结构 */
export interface ChatTurn {
  role: "user" | "assistant";
  content: string;
}

interface AgentState {
  // ---- Agent 多轮对话历史（后端多轮事实继承依赖它）----
  history: ChatTurn[];
  appendTurn: (turn: ChatTurn) => void;
  clearHistory: () => void;

  // ---- 案件工作台当前选中案件 ----
  selectedCaseId: string | null;
  setSelectedCaseId: (id: string | null) => void;
}

export const useAgentStore = create<AgentState>()(
  persist(
    (set) => ({
      history: [],
      appendTurn: (turn) => set((state) => ({ history: [...state.history, turn] })),
      clearHistory: () => set({ history: [] }),

      selectedCaseId: null,
      setSelectedCaseId: (id) => set({ selectedCaseId: id }),
    }),
    {
      name: "labor-ai-agent",
      storage: createJSONStorage(() => sessionStorage),
      // 只持久化数据字段，方法不落盘
      partialize: (state) => ({
        history: state.history,
        selectedCaseId: state.selectedCaseId,
      }),
      skipHydration: true,
    }
  )
);

/** 取当前对话轮数（一问一答算 1 轮） */
export function turnCount(history: ChatTurn[]): number {
  return Math.ceil(history.length / 2);
}
