/**
 * Zustand 全局状态管理
 * 对应评审「状态管理与数据层」第 1 行：Zustand/Jotai/Pinia 轻量级前端状态管理
 *
 * 当前用途：管理 Agent 页对话历史 + 案件工作台选中的案件 ID
 * 替代原先散落在各页面 useState 重复初始化的模式
 */
import { create } from "zustand";

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  timestamp: number;
}

interface AgentState {
  // 对话历史
  messages: ChatMessage[];
  addMessage: (msg: Omit<ChatMessage, "timestamp">) => void;
  clearMessages: () => void;

  // 当前选中案件
  selectedCaseId: string | null;
  setSelectedCaseId: (id: string | null) => void;

  // 审查页文本
  reviewText: string;
  setReviewText: (text: string) => void;
}

export const useAgentStore = create<AgentState>((set) => ({
  messages: [],
  addMessage: (msg) =>
    set((state) => ({
      messages: [...state.messages, { ...msg, timestamp: Date.now() }],
    })),
  clearMessages: () => set({ messages: [] }),

  selectedCaseId: null,
  setSelectedCaseId: (id) => set({ selectedCaseId: id }),

  reviewText: "",
  setReviewText: (text) => set({ reviewText: text }),
}));
