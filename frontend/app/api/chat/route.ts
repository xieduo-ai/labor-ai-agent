// Vercel AI SDK 演示端点：用官方 SDK 替代手写 SSE
// 说明：这是「前端 AI 集成」的推荐首选（图片 3 第 1 行）
import { openai } from "@ai-sdk/openai";
import { streamText } from "ai";

export async function POST(req: Request) {
  const { messages } = await req.json();

  // 走 DeepSeek OpenAI 兼容接口（baseURL 指向 DeepSeek）
  return streamText({
    model: openai("deepseek-chat"),
    system:
      "你是劳动法 AI 助手。回答要简短（≤200字），引用《劳动合同法》具体条款，金额必须给出计算公式。",
    messages,
  }).toTextStreamResponse();
}
